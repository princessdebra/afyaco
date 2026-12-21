"""Guided wellbeing journeys.

A journey is a fixed 7-day plan. Each day's message is built deterministically
here from (a) the approved microsteps library and (b) what the member has
actually recorded - the model is not involved, so nothing can be invented,
no step is ever offered that is not approved, and nothing is claimed as
completed unless the member said so.
"""
import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.wellbeing import MemberIntervention, WellbeingGoal, WellbeingIntervention, WellbeingJourney
from app.services import wellbeing as wellbeing_service

JOURNEYS: dict[str, dict] = {
    "sleep_7day": {
        "title": "7-day sleep journey",
        "area": "sleep",
        "blurb": "One small sleep habit at a time, with a check-in each step of the way.",
        "plan": ["baseline", "step", "followup", "adapt", "reinforce", "step", "reflect"],
    },
    "stress_7day": {
        "title": "7-day stress journey",
        "area": "stress",
        "blurb": "Small, doable ways to reset during a busy week.",
        "plan": ["baseline", "step", "followup", "adapt", "reinforce", "step", "reflect"],
    },
}
DAYS = 7


def catalogue() -> list[dict]:
    return [{"code": c, "title": j["title"], "blurb": j["blurb"], "days": DAYS} for c, j in JOURNEYS.items()]


def _journey_interventions(db: Session, journey: WellbeingJourney) -> list[MemberIntervention]:
    return (
        db.query(MemberIntervention)
        .filter(
            MemberIntervention.tenant_id == journey.tenant_id, MemberIntervention.member_id == journey.member_id,
            MemberIntervention.created_at >= journey.start_date,
        )
        .order_by(MemberIntervention.created_at)
        .all()
    )


def _title(db: Session, intervention_id: uuid.UUID) -> str:
    row = db.get(WellbeingIntervention, intervention_id)
    return row.title if row else "that step"


def _offer(db: Session, journey: WellbeingJourney, area: str, exclude: set[uuid.UUID]) -> str | None:
    candidates = wellbeing_service.find_microsteps(db, journey.tenant_id, journey.member_id, category=area, limit=5)
    for item in candidates:
        if item.id in exclude:
            continue
        wellbeing_service.offer_microstep(db, journey.tenant_id, journey.member_id, item.id)
        note = f" ({' '.join(item.safety_notes)})" if item.safety_notes else ""
        how_long = f" ({item.duration_label})" if item.duration_label else ""
        return (
            f"Today's small step: **{item.title}**{how_long}. {item.description}{note} "
            "Try it when it suits you, and tell me how it goes."
        )
    return None


def build_day_message(db: Session, journey: WellbeingJourney, day: int) -> str:
    """day is 0-based. Returns the chat message for that day."""
    spec = JOURNEYS[journey.code]
    area, title = spec["area"], spec["title"]
    kind = spec["plan"][day]
    head = f"{title} - day {day + 1} of {DAYS}.\n"
    done = _journey_interventions(db, journey)
    last = done[-1] if done else None

    if kind == "baseline":
        return head + "Let's start with where you are right now. A quick check-in from the panel above is a good way to begin, or just tell me how things have been lately."

    if kind in ("step", "adapt"):
        exclude = {last.intervention_id} if (kind == "adapt" and last is not None) else set()
        if kind == "adapt" and last is not None and last.status == "tried" and last.helpful:
            return head + f"You said '{_title(db, last.intervention_id)}' helped. Would you like to keep doing it, or try something different? Just tell me."
        offered = _offer(db, journey, area, exclude)
        if offered:
            lead = "Let's try something a little different. " if kind == "adapt" else ""
            return head + lead + offered
        return head + "I don't have an approved activity to suggest for this goal yet, so today is simply about noticing how you're doing. Tell me whenever you'd like."

    if kind == "followup":
        if last is None:
            return head + "How has your week been going so far? Tell me whenever you're ready."
        name = _title(db, last.intervention_id)
        if last.status == "suggested":
            return head + f"Were you able to try '{name}'? It's completely fine if not - just let me know either way."
        return head + f"Thanks for telling me about '{name}'. How are you feeling about it now?"

    if kind == "reinforce":
        tried = sum(1 for d in done if d.status == "tried")
        if tried:
            return head + f"You've tried {tried} small step{'s' if tried != 1 else ''} this week. That effort is worth noticing."
        return head + "Small steps count whenever you're ready for them - there's no pressure. How are you doing?"

    # reflect: every figure from the database
    p = wellbeing_service.progress(db, journey.tenant_id, journey.member_id, days=DAYS)
    lines = [head + "Here is your week, from what you recorded:"]
    lines.append(f"- Check-ins: {p['checkins']}")
    if p["avg_mood"] is not None:
        lines.append(f"- Average mood {p['avg_mood']}/5, energy {p['avg_energy']}/5, sleep {p['avg_sleep']}/5 (self-reported)")
    lines.append(f"- Small steps offered: {p['microsteps_suggested']}, tried: {p['microsteps_tried']}, found helpful: {p['microsteps_helpful']}")
    lines.append("Would you like to keep working on this next week, or focus on something else?")
    return "\n".join(lines)


def active_journey(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> WellbeingJourney | None:
    return (
        db.query(WellbeingJourney)
        .filter(WellbeingJourney.tenant_id == tenant_id, WellbeingJourney.member_id == member_id, WellbeingJourney.status == "active")
        .first()
    )


def day_number(journey: WellbeingJourney, now: datetime) -> int:
    """1-based day the journey is on, capped at DAYS."""
    return max(1, min(DAYS, (now - journey.start_date).days + 1))


def ensure_goal(db: Session, journey: WellbeingJourney) -> None:
    """Starting a journey implies the matching goal."""
    area = JOURNEYS[journey.code]["area"]
    wellbeing_service.set_goals(db, journey.tenant_id, journey.member_id, [area])
