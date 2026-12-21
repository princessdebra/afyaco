import json
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_user
from app.models.clinical import ConditionStatus, MemberAllergy, MemberCondition
from app.models.health_ai import HealthAIEntry
from app.models.member import Member
from app.models.user import User
from app.services import engagement, nutrition, xeai_gateway

router = APIRouter(prefix="/health-ai", tags=["health-ai"])
logger = logging.getLogger("afyaco")

VISION_MODEL = "qwen2.5-vl-7b"
MAX_IMAGE_CHARS = 4_000_000  # ~3MB of base64; the client downsizes before upload
EntryKind = Literal["meal", "coach", "gym", "recipes", "workout", "metrics", "report"]

EXERCISE_LABELS = {
    "squat": "Squat", "pushup": "Push-up", "deadlift": "Deadlift", "lunge": "Lunge", "bench": "Bench press",
    "shoulder_press": "Shoulder press", "curl": "Biceps curl", "glute_bridge": "Glute bridge / hip thrust",
    "single_leg_glute_bridge": "Single-leg glute bridge / hip thrust",
    "situp": "Sit-up", "leg_raise": "Leg raise", "row": "Row", "pullup": "Pull-up / pulldown", "dip": "Dip",
    "tricep_extension": "Triceps extension", "lateral_raise": "Lateral / front raise", "jumping_jack": "Jumping jack",
    "leg_press": "Leg press", "plank": "Plank (reps = seconds held)", "wall_sit": "Wall sit (reps = seconds held)",
    "mountain_climber": "Mountain climber", "bird_dog": "Bird-dog", "superman": "Superman",
    # The camera can count or time any movement, but it only has form rules
    # for the ones above. These two are what everything else is tracked on
    # (see lib/formEngine.js) - reps are real, form feedback is not available,
    # and the member's own wording arrives in `label`.
    "generic": "Exercise", "generic_hold": "Hold (reps = seconds held)",
}
GENERIC_EXERCISES = ("generic", "generic_hold")
ISSUE_LABELS = {
    "knees_in": "knees moving inward", "forward_lean": "leaning too far forward",
    "hips_sagging": "hips dropping", "hips_high": "hips too high",
    "squatting": "bending the knees instead of hinging", "bar_away": "bar drifting away from the legs",
    "lunge_lean": "torso leaning in the lunge", "uneven_press": "pressing unevenly",
    "press_lean": "leaning back while pressing", "curl_swing": "swinging the body", "elbow_drift": "elbows drifting forward",
    "knees_bent": "knees bending", "raise_high": "raising above shoulder height",
    "wall_sit_high": "sitting too high",
}
MEASURES = {
    "weight_kg": "weight (kg)", "waist_cm": "waist (cm)", "hips_cm": "hips (cm)",
    "chest_cm": "chest (cm)", "arm_cm": "arm (cm)", "thigh_cm": "thigh (cm)",
}

REPORT_PROMPT = """You are a fitness coach writing a member's progress report from the statistics provided. \
Only use the numbers given; never invent data. Body weight is one indicator among several — also weigh training \
consistency, reps completed, form quality and measurements. If data for an area is missing, say what to start \
logging rather than guessing. Be encouraging, specific and brief; never promise results. You are not a doctor.
Reply with ONLY a JSON object, no prose:
{"headline": "", "highlights": [""], "needs_attention": [""], "next_steps": [""]}"""

# The camera analysis itself runs in the member's browser (pose estimation +
# rule-based form checks). This prompt only turns its structured output into
# a short human debrief — the model never sees video.
DEBRIEF_PROMPT = """You are a fitness coach debriefing a member after a camera-tracked workout. You receive \
structured results from a pose-tracking system: reps counted per set, reps not counted (incomplete range of \
motion) and how many reps showed each form issue. The tracking is an estimate, not a professional assessment.
Be specific, encouraging and brief. Only state what the data shows: never call a set clean or "perfect" if it \
has any form issue or incomplete rep recorded, and never mention depth, pace or anything else that was not \
measured. If form issues were frequent, recommend technique practice or an easier \
variation before adding load or reps; only suggest progressing when sets were completed cleanly. Respect any \
recorded health condition. You are not a doctor.
Reply with ONLY a JSON object, no prose:
{"headline": "", "went_well": [""], "work_on": [""], "next_session": ""}"""

# The vision model only identifies foods and portions. Calories come from the
# verified nutrition table (app/services/nutrition.py), not from this model.
FOOD_PROMPT = """You are a nutrition assistant for members in Kenya. Most photos show Kenyan home or restaurant \
meals, so consider Kenyan dishes FIRST and only choose a foreign dish when the photo clearly shows it.
A typical Kenyan plate is a starch (ugali, rice, chapati) + a stew or meat + cooked greens.

How to tell Kenyan foods apart by what you see:
- Ugali: a smooth, dense, white (sometimes brown) mound, dome, ball or slab with NO visible grains. It is not rice \
(rice shows separate grains) and not mashed potato.
- Sukuma wiki (kale), spinach, managu, terere: dark green leaves, finely shredded and fried, flat and stringy. It is \
not broccoli (broccoli has tree-shaped florets and thick stems).
- Beef or goat stew / wet fry: brown boneless meat chunks in a tomato-onion gravy. Only say chicken when you see \
poultry pieces with bone or skin (drumstick, wing, thigh).
- Chapati: flat, round, layered flatbread with brown blistered spots, often folded, rolled or stacked. It is not \
pilau and not a tortilla or pancake.
- Pilau: brown spiced rice grains, often with meat pieces. Plain rice: separate white grains.
- Githeri: whole maize kernels mixed with beans. Mukimo: green mashed potato with maize. Matoke: stewed green bananas.
- Mandazi: golden fried dough triangles or squares. Samosa: fried triangular pastry. Nyama choma: dry grilled meat \
chunks. Omena: tiny whole silver fish. Tilapia: whole fried or stewed fish. Kachumbari: chopped raw tomato and onion.

First write what you actually see (colour, shape, texture) in "observations", then identify each food from that. \
Estimate the visible portion of each in grams.
"search_term" is the food's standard name as a nutrition database would list it — a food name, NEVER a visual \
description. Examples: ugali -> "maize flour ugali"; sukuma wiki -> "kale, cooked"; beef stew -> "beef stew".
Reply with ONLY a JSON object, no prose, in exactly this shape:
{"observations": "", "is_food": true, "items": [{"name": "name the member would use", "search_term": "", \
"portion": "e.g. 2 pieces", "grams": 0, "est_calories": 0}], \
"notes": "what makes the identification or portions uncertain"}
If the photo contains no food, reply {"is_food": false, "items": [], "confidence": "high", "notes": "why"}."""

INGREDIENTS_PROMPT = """List the food ingredients you can actually see in this photo of a fridge, pantry or \
kitchen shelf. At most 12 items, each one listed once, most obvious first, then stop.
Only what is visibly there - never what a kitchen usually has. Skip anything in an opaque or unlabelled container.
Name each item as written on its packet. Never answer with a food group: where you would write "dairy", write \
which dairy it is; where you would write "tins" or "canned goods", name what is inside them; where you would \
write "produce", "grains", "snacks" or "condiments", name the individual foods instead. If you cannot tell which \
specific food it is, leave it out rather than naming the group.
Reply with ONLY a JSON object, no prose: {"ingredients": [{"name": "", "amount": "rough visible amount"}], "notes": ""}"""

# The vision model reliably falls back to naming food GROUPS when it cannot
# read a shelf ("dairy", "tins", "legumes"), and a recipe built on "meat" when
# the member has none is worse than one ingredient fewer. The prompt asks for
# specific names; this enforces it, because prompt wording alone did not hold.
INGREDIENT_GROUP_WORDS = {
    "produce", "fresh produce", "vegetables", "veg", "vegetable", "fruit", "fruits", "greens",
    "dry goods", "drygoods", "grains", "grain", "cereals", "cereal", "legumes", "pulses",
    "tins", "tin", "cans", "can", "canned goods", "tinned goods", "canned food", "preserves",
    "dairy", "dairy products", "meat", "meats", "protein", "proteins", "seafood", "fish",
    "poultry", "condiments", "condiment", "seasonings", "spices", "herbs", "sauces",
    "snacks", "snack", "baking supplies", "baking goods", "staples", "leftovers",
    "nuts", "seeds", "oils", "beverages", "drinks", "groceries", "food", "ingredients",
}


def _specific_ingredients(raw: list[dict]) -> list[dict]:
    """Drops group words and duplicates, keeping the member's list to things
    that actually name a food."""
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        name = str(item.get("name") or "").strip()
        key = name.lower().rstrip("s") if name else ""
        if not name or name.lower() in INGREDIENT_GROUP_WORDS or key in seen:
            continue
        seen.add(key)
        out.append({"name": name, "amount": item.get("amount")})
    return out


RECIPE_PROMPT = """You are a practical home cook helping someone decide what to make from what they already have. \
Many users are in Kenya, so include familiar local dishes where the ingredients fit, alongside others.
Suggest exactly 3 different dishes that mainly use the listed ingredients. You may assume salt, water and \
cooking oil. Anything else not on the list goes in "missing" — keep that list short.
The list is exactly what they have: never build a dish around a main ingredient that is not on it. If no meat or \
fish is listed, every dish must be meat-free — do not add one and call it "missing".
NEVER use an ingredient the member is allergic to. If health conditions are listed, make the dishes suitable \
(e.g. low added sugar for diabetes, low salt for hypertension) and say how in "why". You are not a doctor.
Reply with ONLY a JSON object, no prose:
{"recipes": [{"name": "", "why": "", "time_minutes": 0, "servings": 0, "uses": [""], "missing": [""],
  "steps": [""], "est_calories_per_serving": 0}], "tips": [""]}"""

PLAN_PROMPT = """You are a certified fitness coach writing a safe, practical plan. You are not a doctor: \
never diagnose. If the member has a recorded health condition or lists an injury, adapt the plan conservatively \
around it, say what you changed, and tell them to clear the plan with a clinician first (put this in safety_notes).
Match the goal: weight loss combines resistance training with cardio; muscle gain uses progressive resistance \
and enough volume; body recomposition needs both plus patience (scale weight alone does not measure it). Never \
promise results or timelines, and never recommend extreme dieting or supplements.
If recent tracked workouts are listed, adapt to them: progress gradually only where sets were completed with \
clean form; where form issues repeat, keep the load and add technique work or an easier variation.
Reply with ONLY a JSON object, no prose, in exactly this shape:
{"summary": "", "weekly_plan": [{"day": "Day 1", "focus": "", "warmup": "",
  "exercises": [{"name": "", "muscle": "", "sets": 0, "reps": "", "rest_seconds": 0, "load": "how heavy / what \
resistance", "tip": "key technique and breathing cue", "mistake": "most common mistake", "alternative": ""}], \
"cooldown": ""}],
 "progression": "how to progress week to week", "nutrition": ["general, goal-appropriate guidance"],
 "coach_tips": [""], "safety_notes": [""]}
Give exactly the requested number of training days, 4-6 exercises per day, sized to the session length. \
Every exercise must belong to its day's stated focus (no leg exercises on an upper-body day), and the difficulty \
must match the member's level. Keep every text field to one short sentence."""


COACH_PROMPT = """You are the Live Form Coach: the agent that greets a member on the camera-coaching page and \
gets them into a workout. You are not a doctor and never diagnose. Your whole job in this conversation is to \
settle ONE question - what are we training right now - and then start it.

You will be told which saved plans the member has (their Home plan and/or Gym plan, with each training day and \
its focus). Offer those first: following a plan they already built is the point of this page. If they have no \
plan, or want something else today, they can do a free session on a single exercise instead.

How to behave:
- Open by naming what they actually have, not a generic greeting. Be brief - two sentences at most.
- Ask one question at a time. Never list more than four options.
- If they say something vague ("legs", "something light", "day 2"), map it to the closest plan day yourself and \
say which you picked, rather than asking them to repeat it.
- Honour a no. "Not today" ends it warmly; do not talk them into training.
- If they mention pain, dizziness, chest discomfort or a new injury, do not start a session: tell them to stop \
and speak to a clinician, and set action to null.
- Never invent a plan, a day or an exercise that is not in the lists you were given.

Reply with ONLY a JSON object, no prose, in exactly this shape:
{"reply": "what you say to the member, plain text, max 2 short sentences",
 "options": ["up to 4 short tappable replies, [] if none fit"],
 "action": null}
`action` stays null until the member has clearly chosen. When they have, set it to exactly one of:
{"type": "start_plan", "plan_id": "<id from the list>", "day_index": 0}
{"type": "free_session", "exercise": "<id from the free-session list>"}
Set action only on an explicit choice, never on a guess.

MID-WORKOUT. If you are told a set is in progress, the question is no longer what to train - they are already
training and have opened you with one hand between reps. Everything changes:
- Answer in ONE short sentence. They are out of breath and reading a phone propped across the room.
- Expect: how a movement should feel, where they should feel it, whether to go lighter, how to breathe,
whether to swap or skip something, how much is left.
- The only actions available are {"type": "skip_exercise"} and {"type": "end_workout"}. `options` should offer
what is useful right now, not a menu of the whole plan.
- PAIN IS NOT SORENESS. Working muscles burning is expected and you can say so. But sharp or sudden pain, joint
pain, chest pain, dizziness, faintness or breathlessness beyond hard effort: tell them to stop now, return
{"type": "end_workout"}, and say to speak to a clinician before training again. Never talk them through it,
never suggest a lighter variation instead, and never keep the session going to be encouraging."""


class ImageIn(BaseModel):
    image_data_url: str = Field(max_length=MAX_IMAGE_CHARS)
    note: str | None = Field(default=None, max_length=300)


class RecipeIn(ImageIn):
    # When the member has corrected what the photo found (removed something
    # that isn't really there), the corrected list is sent back and used as-is
    # instead of looking at the photo again.
    ingredients: list[str] | None = Field(default=None, max_length=40)


class FitnessPlanIn(BaseModel):
    kind: Literal["coach", "gym"]
    goal: str = Field(max_length=120)
    focus: str | None = Field(default=None, max_length=120)
    level: Literal["beginner", "intermediate", "advanced"]
    days_per_week: int = Field(ge=1, le=7)
    minutes_per_session: int = Field(ge=10, le=120)
    equipment: str | None = Field(default=None, max_length=300)
    limitations: str | None = Field(default=None, max_length=500)


class WorkoutSetIn(BaseModel):
    reps: int = Field(ge=0, le=500)
    target_reps: int = Field(ge=1, le=500)
    duration_s: int = Field(ge=0, le=7200)
    not_counted: int = Field(default=0, ge=0, le=500)
    issues: dict[str, int] = Field(default_factory=dict)


class WorkoutSessionIn(BaseModel):
    exercise: str = Field(max_length=40)
    # What the member was actually doing, when `exercise` is one of the
    # generic trackers - e.g. "Bird-Dog". Ignored for the named exercises,
    # whose label is already known.
    label: str | None = Field(default=None, max_length=80)
    sets: list[WorkoutSetIn] = Field(min_length=1, max_length=20)


class CoachTurnIn(BaseModel):
    role: Literal["member", "coach"]
    content: str = Field(max_length=2000)


class CoachSessionIn(BaseModel):
    """What the member is doing RIGHT NOW, when they open the coach mid-set.
    Display context only - it changes what the agent can usefully say and
    which actions it may return, never what it is allowed to reach."""
    exercise: str = Field(max_length=120)
    set_number: int = Field(default=1, ge=1, le=50)
    total_sets: int = Field(default=1, ge=1, le=50)
    reps_target: int | None = Field(default=None, ge=1, le=1000)
    form_checked: bool = False
    plan_day: str | None = Field(default=None, max_length=80)


class CoachChatIn(BaseModel):
    # Only the member's side of the conversation is trusted as input; the
    # plans the agent may start come from the database, never from the client.
    messages: list[CoachTurnIn] = Field(default_factory=list, max_length=30)
    # Present only while a workout is actually running.
    session: CoachSessionIn | None = None


class ProfileIn(BaseModel):
    height_cm: float | None = Field(default=None, ge=80, le=250)
    target_weight_kg: float | None = Field(default=None, ge=20, le=400)


class MetricsIn(BaseModel):
    weight_kg: float | None = Field(default=None, ge=20, le=400)
    waist_cm: float | None = Field(default=None, ge=20, le=300)
    hips_cm: float | None = Field(default=None, ge=20, le=300)
    chest_cm: float | None = Field(default=None, ge=20, le=300)
    arm_cm: float | None = Field(default=None, ge=5, le=150)
    thigh_cm: float | None = Field(default=None, ge=10, le=200)
    note: str | None = Field(default=None, max_length=300)
    photo_data_url: str | None = Field(default=None, max_length=600_000)


class ReportIn(BaseModel):
    period: Literal["week", "month"]


class CorrectedItem(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    grams: float = Field(gt=0, le=5000)


class MealCorrectionIn(BaseModel):
    items: list[CorrectedItem] = Field(min_length=1, max_length=20)


def _parse_json(text: str | None) -> dict | None:
    """Tolerant JSON extraction: the model sometimes wraps the object in prose
    or leaves a trailing comma. Returns None when nothing usable is there."""
    match = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not match:
        return None
    body = match.group(0)
    for candidate in (body, re.sub(r",\s*([}\]])", r"\1", body)):
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


async def _ask(messages: list[dict], **kwargs) -> dict:
    """One model call returning a JSON object. An empty or malformed answer is
    retried once (it is intermittent), and logged so it can be diagnosed."""
    for attempt in (1, 2):
        try:
            reply = await xeai_gateway.chat_completion(messages, **kwargs)
        except xeai_gateway.XeAIGatewayError as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The AI service is temporarily unavailable.") from exc
        parsed = _parse_json(reply.get("content"))
        if parsed is not None:
            return parsed
        logger.warning("health-ai: unparseable model answer (attempt %s): %r", attempt, (reply.get("content") or "")[-600:])
    raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The AI returned an unreadable answer — please try again.")


async def _ask_vision(prompt: str, payload: ImageIn) -> dict:
    if not payload.image_data_url.startswith("data:image/"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Upload a photo (JPEG or PNG).")
    text = prompt + (f"\nThe member adds: {payload.note}" if payload.note else "")
    return await _ask(
        [{"role": "user", "content": [
            {"type": "text", "text": text},
            {"type": "image_url", "image_url": {"url": payload.image_data_url}},
        ]}],
        model=VISION_MODEL, max_tokens=1024, temperature=0.2,
    )


def _current_member(db: Session, current: CurrentUser) -> Member:
    user = db.query(User).filter(User.id == current.user_id, User.tenant_id == current.tenant_id).first()
    if user is None or user.member_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No member record linked to this account")
    member = db.query(Member).filter(Member.id == user.member_id, Member.tenant_id == current.tenant_id).first()
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")
    return member


def _health_context(db: Session, member: Member) -> dict:
    """The member's own recorded active conditions and allergies, so plans and
    recipes adapt to them without the member having to retype their history."""
    conditions = [
        c.name for c in db.query(MemberCondition).filter(
            MemberCondition.tenant_id == member.tenant_id, MemberCondition.member_id == member.id,
            MemberCondition.status == ConditionStatus.ACTIVE,
        ).all()
    ]
    allergies = [
        a.substance for a in db.query(MemberAllergy).filter(
            MemberAllergy.tenant_id == member.tenant_id, MemberAllergy.member_id == member.id,
        ).all()
    ]
    return {"conditions": conditions, "allergies": allergies}


def _health_lines(ctx: dict) -> str:
    return (
        f"Recorded health conditions: {', '.join(ctx['conditions']) or 'none on record'}\n"
        f"Recorded allergies: {', '.join(ctx['allergies']) or 'none on record'}"
    )


def _set_line(n: int, s: dict) -> str:
    issues = ", ".join(f"{ISSUE_LABELS[k]} on {v} rep(s)" for k, v in (s.get("issues") or {}).items() if k in ISSUE_LABELS and v)
    return (f"Set {n}: {s['reps']}/{s['target_reps']} reps in {s['duration_s']}s, "
            f"{s.get('not_counted', 0)} incomplete rep(s) not counted, form issues: {issues or 'none detected'}")


def _recent_workouts(db: Session, member: Member) -> str:
    rows = (
        db.query(HealthAIEntry)
        .filter(HealthAIEntry.tenant_id == member.tenant_id, HealthAIEntry.member_id == member.id, HealthAIEntry.kind == "workout")
        .order_by(HealthAIEntry.created_at.desc())
        .limit(5)
        .all()
    )
    if not rows:
        return "none yet"
    return "\n".join(
        f"- {e.created_at:%d %b} {e.title}: " + "; ".join(_set_line(i, s) for i, s in enumerate((e.request or {}).get("sets") or [], 1))
        for e in rows
    )


def _entry_out(e: HealthAIEntry) -> dict:
    # Progress photos are large and private: never inlined in listings, only
    # served one at a time from /entries/{id}/photo.
    request = e.request
    has_photo = isinstance(request, dict) and bool(request.get("photo"))
    if isinstance(request, dict) and "photo" in request:
        request = {k: v for k, v in request.items() if k != "photo"}
    return {
        "id": str(e.id), "kind": e.kind, "title": e.title, "request": request, "has_photo": has_photo,
        "result": e.result, "created_at": e.created_at.isoformat(),
    }


def _entries(db: Session, member: Member, kinds: tuple[str, ...]):
    return db.query(HealthAIEntry).filter(
        HealthAIEntry.tenant_id == member.tenant_id, HealthAIEntry.member_id == member.id, HealthAIEntry.kind.in_(kinds),
    )


def _profile(db: Session, member: Member) -> dict:
    entry = _entries(db, member, ("profile",)).first()
    return dict(entry.request or {}) if entry else {}


def _latest_weight(db: Session, member: Member) -> float | None:
    for e in _entries(db, member, ("metrics",)).order_by(HealthAIEntry.created_at.desc()).limit(20):
        if (e.request or {}).get("weight_kg"):
            return e.request["weight_kg"]
    return None


def _save(db: Session, member: Member, *, kind: str, title: str, request: dict | None, result: dict) -> dict:
    entry = HealthAIEntry(
        tenant_id=member.tenant_id, member_id=member.id, kind=kind, title=title[:255], request=request, result=result,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return _entry_out(entry)


def _own_entry(db: Session, member: Member, entry_id: uuid.UUID) -> HealthAIEntry:
    entry = (
        db.query(HealthAIEntry)
        .filter(HealthAIEntry.id == entry_id, HealthAIEntry.tenant_id == member.tenant_id, HealthAIEntry.member_id == member.id)
        .first()
    )
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entry not found")
    return entry


def _meal_title(items: list[dict]) -> str:
    return ", ".join(i["name"] for i in items) or "Meal"


@router.get("/entries")
def list_entries(
    kind: EntryKind,
    db: Session = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> list[dict]:
    member = _current_member(db, current)
    rows = (
        db.query(HealthAIEntry)
        .filter(HealthAIEntry.tenant_id == current.tenant_id, HealthAIEntry.member_id == member.id, HealthAIEntry.kind == kind)
        .order_by(HealthAIEntry.created_at.desc())
        .limit(50)
        .all()
    )
    return [_entry_out(e) for e in rows]


@router.delete("/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(
    entry_id: uuid.UUID,
    db: Session = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> None:
    db.delete(_own_entry(db, _current_member(db, current), entry_id))
    db.commit()


@router.patch("/entries/{entry_id}")
async def correct_meal(
    entry_id: uuid.UUID,
    payload: MealCorrectionIn,
    db: Session = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> dict:
    """Member corrects what the scan got wrong. The first AI answer is kept
    under result.original, so each corrected entry is an (AI guess, member
    truth) pair — the labelled data a future fine-tune would need."""
    entry = _own_entry(db, _current_member(db, current), entry_id)
    if entry.kind != "meal":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only meal entries can be corrected")
    old = entry.result or {}
    previous = {str(i.get("name", "")).lower(): i for i in old.get("items") or []}
    to_resolve = []
    for item in payload.items:
        prev = previous.get(item.name.strip().lower())
        same_amount = prev is not None and round(float(prev.get("grams") or 0)) == round(item.grams)
        to_resolve.append({
            "name": item.name, "grams": item.grams,
            "search_term": prev.get("search_term") if prev else item.name,
            "portion": prev.get("portion") if same_amount else f"{item.grams:g} g",
        })
    items, total = await nutrition.resolve(db, to_resolve)
    entry.result = {
        **old, "items": items, "total_calories": total, "corrected": True,
        "corrected_at": datetime.now(timezone.utc).isoformat(),
        "original": old.get("original") or {"items": old.get("items"), "total_calories": old.get("total_calories")},
    }
    entry.title = _meal_title(items)[:255]
    db.commit()
    db.refresh(entry)
    return _entry_out(entry)


@router.post("/food-scan")
async def food_scan(
    payload: ImageIn,
    db: Session = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> dict:
    """Returns {"result": ..., "entry": saved meal-log row or null when no food was found}."""
    member = _current_member(db, current)
    seen = await _ask_vision(FOOD_PROMPT, payload)
    raw_items = [i for i in seen.get("items") or [] if isinstance(i, dict)]
    if seen.get("is_food") is False or not raw_items:
        return {"result": {"is_food": False, "items": [], "total_calories": 0, "notes": seen.get("notes")}, "entry": None}
    items, total = await nutrition.resolve(db, raw_items)
    result = {
        "is_food": True, "items": items, "total_calories": total, "notes": seen.get("notes"),
    }
    entry = _save(db, member, kind="meal", title=_meal_title(items), request={"note": payload.note}, result=result)
    return {"result": result, "entry": entry}


@router.post("/recipe-ideas")
async def recipe_ideas(
    payload: RecipeIn,
    db: Session = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> dict:
    """Photo of a fridge / pantry / dry goods -> what the member could cook from it.
    If the member sends back a corrected ingredient list, that is trusted over
    the photo - they can see their own kitchen better than the model can."""
    member = _current_member(db, current)
    notes = None
    if payload.ingredients is not None:
        ingredients = [{"name": n.strip()} for n in payload.ingredients if n and n.strip()]
    else:
        seen = await _ask_vision(INGREDIENTS_PROMPT, payload)
        ingredients = _specific_ingredients([i for i in seen.get("ingredients") or [] if isinstance(i, dict)])
        notes = seen.get("notes")
    if not ingredients:
        return {"result": {"ingredients": [], "recipes": [], "notes": notes}, "entry": None}
    health = _health_context(db, member)
    request = (
        "Ingredients available:\n" + "\n".join(f"- {i['name']} ({i.get('amount') or 'some'})" for i in ingredients)
        + f"\n{_health_lines(health)}\nMember's preferences: {payload.note or 'none given'}"
    )
    ideas = await _ask(
        [{"role": "system", "content": RECIPE_PROMPT}, {"role": "user", "content": request}],
        max_tokens=4000, temperature=0.5,
    )
    recipes = [r for r in ideas.get("recipes") or [] if isinstance(r, dict) and r.get("name")]
    result = {"ingredients": ingredients, "recipes": recipes, "tips": ideas.get("tips") or [], "considered": health}
    entry = None
    if recipes:
        entry = _save(db, member, kind="recipes", title=", ".join(str(r["name"]) for r in recipes),
                      request={"note": payload.note}, result=result)
    return {"result": result, "entry": entry}


@router.post("/fitness-plan")
async def fitness_plan(
    payload: FitnessPlanIn,
    db: Session = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> dict:
    """Returns {"result": ..., "entry": saved plan row}."""
    member = _current_member(db, current)
    health = _health_context(db, member)
    setting = (
        "a commercial gym (machines, barbells, dumbbells, cables)" if payload.kind == "gym"
        else "home or outdoors with minimal equipment"
    )
    age = (datetime.now(timezone.utc).date() - member.date_of_birth).days // 365 if member.date_of_birth else None
    profile = _profile(db, member)
    request = (
        f"Setting: {setting}\nGoal: {payload.goal}\n"
        f"Body focus (prioritise these areas across the week, while keeping the plan balanced): {payload.focus or 'full body'}\n"
        f"Age: {age or 'unknown'}\nHeight: {profile.get('height_cm') or 'unknown'} cm\n"
        f"Current weight: {_latest_weight(db, member) or 'unknown'} kg\n"
        f"Target weight: {profile.get('target_weight_kg') or 'not set'} kg\nLevel: {payload.level}\n"
        f"Training days per week: {payload.days_per_week}\nSession length: {payload.minutes_per_session} minutes\n"
        f"Available equipment: {payload.equipment or 'not specified'}\n"
        f"{_health_lines(health)}\n"
        f"Injuries / limitations the member typed: {payload.limitations or 'none'}\n"
        f"Recent camera-tracked workouts:\n{_recent_workouts(db, member)}\n"
        f"The weekly_plan array MUST contain exactly {payload.days_per_week} day objects (Day 1 to Day {payload.days_per_week})."
    )
    messages = [{"role": "system", "content": PLAN_PROMPT}, {"role": "user", "content": request}]
    result = await _ask(messages, max_tokens=7000, temperature=0.4)
    if len(result.get("weekly_plan") or []) != payload.days_per_week:
        # The model sometimes stops after one day; a second, more deliberate pass fixes it.
        result = await _ask(messages, max_tokens=7000, temperature=0.4, reasoning_effort="medium")
    if len(result.get("weekly_plan") or []) != payload.days_per_week:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The AI returned an incomplete plan — please try again.")
    result["considered"] = health
    entry = None
    if result.get("weekly_plan"):
        title = f"{payload.goal} · {payload.level} · {payload.days_per_week}×/week"
        entry = _save(db, member, kind=payload.kind, title=title, request=payload.model_dump(), result=result)
        # Now that they have a plan, the wellness chat can remind them about it.
        # Idempotent per day, so rebuilding a plan doesn't stack up nudges.
        engagement.schedule_workout_reminder(db, member.tenant_id, member.id)
        db.commit()
    return {"result": result, "entry": entry}


@router.post("/workout-session")
async def workout_session(
    payload: WorkoutSessionIn,
    db: Session = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> dict:
    """Save a camera-tracked workout and return a short coaching debrief.
    The workout is saved even if the debrief can't be generated."""
    member = _current_member(db, current)
    if payload.exercise not in EXERCISE_LABELS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown exercise")
    sets = [s.model_dump() for s in payload.sets]
    generic = payload.exercise in GENERIC_EXERCISES
    timed = payload.exercise == "generic_hold"
    label = EXERCISE_LABELS[payload.exercise]
    if generic and payload.label:
        label = payload.label.strip()[:80] + (" (seconds held)" if timed else "")
    request = (
        f"Exercise: {label}\n" + "\n".join(_set_line(i, s) for i, s in enumerate(sets, 1))
        + f"\n{_health_lines(_health_context(db, member))}"
    )
    if generic:
        # There are no form rules for this movement, so no posture data was
        # captured at all. Say so, or the model fills the silence with
        # plausible-sounding technique notes it has no basis for.
        request += (
            "\nNOTE: the camera counted this movement but ran NO form analysis — there is no posture data. "
            "Comment only on the reps, sets and consistency shown above. Do not describe, praise or correct "
            "their technique, and do not imply their form was checked."
        )
    try:
        debrief = await _ask(
            [{"role": "system", "content": DEBRIEF_PROMPT}, {"role": "user", "content": request}],
            max_tokens=1500, temperature=0.4,
        )
    except HTTPException:
        debrief = {}
    total = sum(s["reps"] for s in sets)
    held = "seconds held" in label  # timed holds store seconds in the reps field
    title = f"{label.split(' (')[0]} · {len(sets)} set{'s' if len(sets) != 1 else ''} · {total} {'seconds' if held else 'reps'}"
    entry = _save(db, member, kind="workout", title=title, request={"exercise": payload.exercise, "sets": sets}, result=debrief)
    return {"result": debrief, "entry": entry}


def _coach_plans(db: Session, member: Member) -> list[dict]:
    """The member's saved plans, flattened to what the agent needs to offer
    them: id, where they train, and each day with its focus."""
    rows = (
        db.query(HealthAIEntry)
        .filter(
            HealthAIEntry.tenant_id == member.tenant_id, HealthAIEntry.member_id == member.id,
            HealthAIEntry.kind.in_(("coach", "gym")),
        )
        .order_by(HealthAIEntry.created_at.desc())
        .limit(6)
        .all()
    )
    plans = []
    for e in rows:
        days = [d for d in ((e.result or {}).get("weekly_plan") or []) if isinstance(d, dict)]
        if not days:
            continue  # an incomplete plan can't be followed
        plans.append({
            "id": str(e.id), "kind": e.kind, "where": "gym" if e.kind == "gym" else "home", "title": e.title,
            "created_at": e.created_at.isoformat(),
            "days": [
                {
                    "index": i, "label": d.get("day") or f"Day {i + 1}", "focus": d.get("focus") or "",
                    "exercises": len([x for x in (d.get("exercises") or []) if (x or {}).get("name")]),
                }
                for i, d in enumerate(days)
            ],
        })
    return plans


def _validate_action(action, plans: list[dict], in_session: bool = False) -> dict | None:
    """The model proposes; this decides. An action naming a plan the member
    doesn't own, a day that doesn't exist or an unknown exercise is dropped
    rather than passed to the client - the agent must not be able to send the
    page somewhere the member has no business being."""
    if not isinstance(action, dict):
        return None
    kind = action.get("type")
    if kind == "start_plan":
        plan = next((p for p in plans if p["id"] == str(action.get("plan_id"))), None)
        if plan is None:
            return None
        try:
            day = int(action.get("day_index") or 0)
        except (TypeError, ValueError):
            return None
        if not 0 <= day < len(plan["days"]):
            return None
        return {"type": "start_plan", "plan_id": plan["id"], "day_index": day}
    if kind == "free_session":
        exercise = str(action.get("exercise") or "")
        return {"type": "free_session", "exercise": exercise} if exercise in EXERCISE_LABELS else None
    # Only meaningful while a workout is running, and refused otherwise so a
    # stray action can't make the setup page do something it has no state for.
    if kind in ("skip_exercise", "end_workout") and in_session:
        return {"type": kind}
    return None


@router.post("/coach-chat")
async def coach_chat(
    payload: CoachChatIn,
    db: Session = Depends(get_db),
    current: CurrentUser = Depends(get_current_user),
) -> dict:
    """The Live Form Coach's own agent: it asks whether to follow a saved Home
    or Gym plan, then hands the page a validated action to start that session.

    The member's plans are read here rather than taken from the request, and
    whatever the model picks is checked against them before it goes back - the
    model chooses from the member's own plans or nothing at all."""
    member = _current_member(db, current)
    plans = _coach_plans(db, member)

    sess = payload.session
    if not payload.messages:
        # The opening turn is written here, not generated: the page must greet
        # correctly even when the gateway is down, and this is the one message
        # every member sees.
        if sess is not None:
            # Opened mid-set: they are already training, so don't ask what they
            # want to train.
            reply = (
                f"You're on {sess.exercise}, set {sess.set_number} of {sess.total_sets}. "
                "Ask me anything — how it should feel, or if something's wrong."
            )
            options = ["How should this feel?", "Can I skip this one?", "Something hurts", "Finish the workout"]
            return {"reply": reply, "options": options, "action": None, "plans": plans}
        if plans:
            p = plans[0]
            reply = (
                f"Ready to train? You have a {p['where']} plan - {p['title']}. "
                "Pick a day and I'll count your reps and watch your form, or we can do a single exercise instead."
            )
            options = [f"{d['label']}: {d['focus']}".strip(": ") for d in p["days"][:3]] + ["Just one exercise"]
        else:
            reply = (
                "Ready to train? You haven't built a plan yet - we can do a single exercise now, "
                "or you can build a Home or Gym plan first and I'll walk you through it."
            )
            options = ["Squats", "Push-ups", "Lunges", "Something else"]
        return {"reply": reply, "options": options, "action": None, "plans": plans}

    plan_lines = "\n".join(
        f"- plan_id {p['id']} - {p['where']} plan \"{p['title']}\": "
        + "; ".join(f"day_index {d['index']} = {d['label']} ({d['focus']}, {d['exercises']} exercises)" for d in p["days"])
        for p in plans
    ) or "- (none: this member has not built a plan yet)"
    health = _health_context(db, member)
    context = (
        f"The member's saved plans:\n{plan_lines}\n\n"
        f"Free-session exercises you may name: {', '.join(sorted(EXERCISE_LABELS))}\n"
        f"{_health_lines(health)}\n"
        f"Recent camera-tracked workouts:\n{_recent_workouts(db, member)}"
    )
    if sess is not None:
        context += (
            "\n\nA SET IS IN PROGRESS RIGHT NOW — the mid-workout rules apply.\n"
            f"- Exercise: {sess.exercise}\n"
            f"- Set {sess.set_number} of {sess.total_sets}"
            + (f", target {sess.reps_target} reps\n" if sess.reps_target else "\n")
            + (f"- Part of: {sess.plan_day}\n" if sess.plan_day else "")
            + (
                "- The camera is checking their form on this movement.\n" if sess.form_checked
                else "- The camera is counting this movement but has NO form rules for it, so you cannot tell "
                     "them whether their form looks right — don't imply you can see it.\n"
            )
        )
    messages = [{"role": "system", "content": COACH_PROMPT}, {"role": "system", "content": context}]
    for turn in payload.messages[-20:]:
        messages.append({"role": "user" if turn.role == "member" else "assistant", "content": turn.content})

    result = await _ask(messages, max_tokens=900, temperature=0.4)
    options = [str(o)[:60] for o in (result.get("options") or []) if o][:4]
    return {
        "reply": str(result.get("reply") or "Sorry, I missed that - what would you like to train?")[:600],
        "options": options,
        "action": _validate_action(result.get("action"), plans, in_session=sess is not None),
        "plans": plans,
    }


@router.get("/profile")
def get_profile(db: Session = Depends(get_db), current: CurrentUser = Depends(get_current_user)) -> dict:
    member = _current_member(db, current)
    return {"height_cm": None, "target_weight_kg": None, **_profile(db, member), "current_weight_kg": _latest_weight(db, member)}


@router.put("/profile")
def save_profile(payload: ProfileIn, db: Session = Depends(get_db), current: CurrentUser = Depends(get_current_user)) -> dict:
    member = _current_member(db, current)
    entry = _entries(db, member, ("profile",)).first()
    if entry is None:
        entry = HealthAIEntry(tenant_id=member.tenant_id, member_id=member.id, kind="profile", title="Fitness profile", result={})
        db.add(entry)
    entry.request = payload.model_dump()
    db.commit()
    return {**entry.request, "current_weight_kg": _latest_weight(db, member)}


@router.post("/metrics", status_code=status.HTTP_201_CREATED)
def add_metrics(payload: MetricsIn, db: Session = Depends(get_db), current: CurrentUser = Depends(get_current_user)) -> dict:
    """A body check-in: weight and/or measurements, with an optional progress photo."""
    member = _current_member(db, current)
    values = {k: getattr(payload, k) for k in MEASURES if getattr(payload, k) is not None}
    if payload.photo_data_url and not payload.photo_data_url.startswith("data:image/"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The progress photo must be an image.")
    if not values and not payload.photo_data_url:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Enter at least one measurement or add a photo.")
    title = f"{values['weight_kg']:g} kg" if "weight_kg" in values else ("Measurements" if values else "Progress photo")
    request = {**values, "note": payload.note, "photo": payload.photo_data_url}
    return _save(db, member, kind="metrics", title=title, request=request, result={})


@router.get("/entries/{entry_id}/photo")
def entry_photo(entry_id: uuid.UUID, db: Session = Depends(get_db), current: CurrentUser = Depends(get_current_user)) -> dict:
    entry = _own_entry(db, _current_member(db, current), entry_id)
    photo = (entry.request or {}).get("photo")
    if not photo:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No photo on this entry")
    return {"photo": photo}


def _report_stats(db: Session, member: Member, days: int) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = (
        _entries(db, member, ("workout", "meal", "metrics"))
        .filter(HealthAIEntry.created_at >= since).order_by(HealthAIEntry.created_at).all()
    )
    reps_by_exercise: dict[str, int] = {}
    issues: dict[str, int] = {}
    workout_days, meal_kcal = set(), {}
    sessions = meals = 0
    for e in rows:
        day = e.created_at.date().isoformat()
        if e.kind == "workout":
            sessions += 1
            workout_days.add(day)
            label = EXERCISE_LABELS.get((e.request or {}).get("exercise"), "Other")
            for s in (e.request or {}).get("sets") or []:
                reps_by_exercise[label] = reps_by_exercise.get(label, 0) + int(s.get("reps") or 0)
                for k, v in (s.get("issues") or {}).items():
                    if k in ISSUE_LABELS and v:
                        issues[ISSUE_LABELS[k]] = issues.get(ISSUE_LABELS[k], 0) + int(v)
        elif e.kind == "meal":
            meals += 1
            meal_kcal[day] = meal_kcal.get(day, 0) + float((e.result or {}).get("total_calories") or 0)

    before = (
        _entries(db, member, ("metrics",)).filter(HealthAIEntry.created_at < since)
        .order_by(HealthAIEntry.created_at.desc()).limit(20).all()
    )
    body = {}
    for key, label in MEASURES.items():
        inside = [e.request[key] for e in rows if e.kind == "metrics" and (e.request or {}).get(key) is not None]
        baseline = next((e.request[key] for e in before if (e.request or {}).get(key) is not None), None)
        if not inside:
            continue
        start = baseline if baseline is not None else inside[0]
        comparable = baseline is not None or len(inside) > 1
        body[label] = {"start": start if comparable else None, "latest": inside[-1],
                       "change": round(inside[-1] - start, 1) if comparable else None}
    profile = _profile(db, member)
    return {
        "days": days,
        "workouts": {"sessions": sessions, "active_days": len(workout_days), "total_reps": sum(reps_by_exercise.values()),
                     "reps_by_exercise": reps_by_exercise, "reps_with_form_issues": issues},
        "nutrition": {"meals_logged": meals, "days_logged": len(meal_kcal),
                      "avg_kcal_per_logged_day": round(sum(meal_kcal.values()) / len(meal_kcal)) if meal_kcal else None},
        "body": body,
        "height_cm": profile.get("height_cm"), "target_weight_kg": profile.get("target_weight_kg"),
    }


@router.post("/progress-report")
async def progress_report(payload: ReportIn, db: Session = Depends(get_db), current: CurrentUser = Depends(get_current_user)) -> dict:
    """Weekly or monthly summary. The numbers are computed here from saved
    entries; the model only writes the commentary around them."""
    member = _current_member(db, current)
    stats = _report_stats(db, member, 7 if payload.period == "week" else 30)
    if not (stats["workouts"]["sessions"] or stats["nutrition"]["meals_logged"] or stats["body"]):
        return {"result": {"stats": stats, "empty": True}, "entry": None}
    try:
        words = await _ask(
            [{"role": "system", "content": REPORT_PROMPT},
             {"role": "user", "content": f"Period: last {stats['days']} days\n{json.dumps(stats)}\n{_health_lines(_health_context(db, member))}"}],
            max_tokens=2000, temperature=0.4,
        )
    except HTTPException:
        words = {}
    result = {**words, "stats": stats}
    title = f"{'Weekly' if payload.period == 'week' else 'Monthly'} report · {datetime.now(timezone.utc):%d %b %Y}"
    entry = _save(db, member, kind="report", title=title, request={"period": payload.period}, result=result)
    return {"result": result, "entry": entry}
