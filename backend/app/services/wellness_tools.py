import uuid
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.adapters.registry import get_adapter
from app.models.appointment import Appointment, AppointmentMode, AppointmentStatus
from app.models.claim import Claim
from app.models.consultation import ClinicalRecommendation
from app.models.member import Member
from app.models.provider import Provider, ProviderType
from app.models.tenant import Tenant
from app.services import appointments as appointments_service
from app.services import audit
from app.services import wellbeing as wellbeing_service
from app.models.wellbeing import GOAL_AREAS, MemberIntervention

# Each tool wraps an existing service/endpoint and is hard-scoped to the
# authenticated member's own member_id in Python — never trusts a
# member_id/appointment_id argument from the model without re-checking it
# belongs to this member. This is what the "no cross-member data leakage"
# guarantee actually rests on, not the system prompt.

TOOL_SCHEMAS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "list_my_appointments",
            "description": "List the member's own appointments (upcoming and past).",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_doctors",
            "description": "Search the member's provider panel for a doctor, optionally by specialty.",
            "parameters": {
                "type": "object",
                "properties": {"specialty": {"type": "string", "description": "e.g. 'general practice', 'psychiatry'"}},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "book_appointment",
            "description": (
                "Book a remote (telemedicine) consultation for the member with a given provider. The member "
                "chooses video vs. chat themselves when they join at the scheduled time — this tool does not "
                "take that as an argument."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "provider_id": {"type": "string", "description": "UUID of the provider, from find_doctors"},
                    "scheduled_at": {"type": "string", "description": "ISO 8601 datetime, with timezone offset"},
                    "reason": {"type": "string"},
                },
                "required": ["provider_id", "scheduled_at"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_appointment",
            "description": "Cancel one of the member's own upcoming appointments.",
            "parameters": {
                "type": "object",
                "properties": {"appointment_id": {"type": "string"}},
                "required": ["appointment_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_my_prescriptions",
            "description": "List the member's own prescriptions and their fulfilment status.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_my_lab_tests",
            "description": "List the member's own lab test orders and their status.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_my_claims",
            "description": "List the member's own insurance claims and their status.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_my_benefits",
            "description": "Look up the member's current benefit balances from the insurer (live, not cached).",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_my_wellbeing_profile",
            "description": "Get the member's wellbeing profile: active goals, preferences and latest self-reported check-in. Returns consent_required if they have not opted in to personalised support.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_my_wellbeing_goals",
            "description": "Set the member's wellbeing goals. Only call after the member has said which goals they want.",
            "parameters": {
                "type": "object",
                "properties": {"areas": {"type": "array", "items": {"type": "string", "enum": list(GOAL_AREAS)}}},
                "required": ["areas"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_wellbeing_checkin",
            "description": "Record a self-reported check-in. Each of mood, energy and sleep is a whole number 1 (lowest) to 5 (highest) that the MEMBER gave you - never estimate them.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mood": {"type": "integer", "minimum": 1, "maximum": 5},
                    "energy": {"type": "integer", "minimum": 1, "maximum": 5},
                    "sleep": {"type": "integer", "minimum": 1, "maximum": 5},
                    "note": {"type": "string"},
                },
                "required": ["mood", "energy", "sleep"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_wellbeing_microsteps",
            "description": "Find small, approved wellbeing actions (microsteps) suited to the member. Offer at most ONE to the member, using its title and description exactly as returned.",
            "parameters": {
                "type": "object",
                "properties": {"category": {"type": "string", "enum": list(GOAL_AREAS)}},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_intervention_feedback",
            "description": "Record what the member said about a microstep: tried or skipped, and, if they volunteered it, whether it helped. Only call with what the member actually told you - never ask this as a condition for anything, it is always optional. Leave intervention_id out when the member is replying about something they tried recently without naming it by ID (the normal case in conversation) - it resolves to their most recent untried-on-feedback microstep automatically. Only pass intervention_id when you yourself just offered a specific one via find_wellbeing_microsteps earlier in this same conversation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "intervention_id": {"type": "string"},
                    "status": {"type": "string", "enum": ["tried", "skipped"]},
                    "rating": {"type": "string", "enum": ["helped", "neutral", "not_helpful", "unsure"]},
                    "feedback": {"type": "string"},
                },
                "required": ["status"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_weekly_reflection",
            "description": "Record the member's answer to one or more weekly reflection questions: what went well, what they found difficult, what they'd like to focus on next week. Only call with what they actually said - any field may be left out, and you may call this more than once across the conversation as they answer each question in turn; an earlier answer is kept unless they give a new one. Use skip=true only if they say they'd rather skip this week's reflection.",
            "parameters": {
                "type": "object",
                "properties": {
                    "went_well": {"type": "string"},
                    "found_difficult": {"type": "string"},
                    "focus_next": {"type": "string"},
                    "skip": {"type": "boolean"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_my_wellbeing_progress",
            "description": "Get the member's real progress figures for the last 7 days (check-ins, averages, microsteps tried). Report only these numbers.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_wellbeing_journey",
            "description": "Start a guided 7-day journey that posts one small step here each day. Only call after the member has clearly agreed to start it. Available: sleep_7day, stress_7day.",
            "parameters": {
                "type": "object",
                "properties": {"code": {"type": "string", "enum": ["sleep_7day", "stress_7day"]}},
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_available_wellbeing_challenges",
            "description": "List the approved wellbeing challenges the member could join. Offer at most one or two, using their title and description exactly as returned.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "join_wellbeing_challenge",
            "description": "Enrol the member in a challenge. Only call after the member has clearly agreed to join it.",
            "parameters": {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "log_challenge_progress",
            "description": "Record that the member did today's challenge activity. ONLY call when the member has told you they did it today - never assume it.",
            "parameters": {"type": "object", "properties": {"member_challenge_id": {"type": "string"}}, "required": ["member_challenge_id"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_my_rewards",
            "description": "Get the member's points, current streak, badges and active challenges with progress. Report only these figures.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_human_support",
            "description": "Create a real hand-off to a person on the support team. Use when the member asks to talk to a human or you cannot help. This is NOT for emergencies - for those give the emergency guidance instead.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string", "description": "One short sentence on what the member needs"},
                    "urgency": {"type": "string", "enum": ["routine", "urgent"]},
                },
                "required": ["reason"],
            },
        },
    },
]


class ToolContext:
    """Everything a tool implementation needs, assembled once per WS
    connection from the authenticated session — never from model output."""

    def __init__(self, db: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID, member: Member, conversation_id: uuid.UUID | None = None):
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.member = member
        self.conversation_id = conversation_id


async def list_my_appointments(ctx: ToolContext, args: dict) -> dict:
    rows = (
        ctx.db.query(Appointment)
        .filter(Appointment.tenant_id == ctx.tenant_id, Appointment.member_id == ctx.member.id)
        .order_by(Appointment.scheduled_at.desc())
        .limit(20)
        .all()
    )
    return {
        "appointments": [
            {
                "id": str(a.id), "provider_id": str(a.provider_id), "mode": a.mode,
                "scheduled_at": a.scheduled_at.isoformat(), "status": a.status.value,
            }
            for a in rows
        ]
    }


async def find_doctors(ctx: ToolContext, args: dict) -> dict:
    query = ctx.db.query(Provider).filter(
        Provider.tenant_id == ctx.tenant_id, Provider.is_active.is_(True), Provider.type == ProviderType.CLINICIAN,
    )
    specialty = args.get("specialty")
    if specialty:
        # Fuzzy, case-insensitive match — the model's phrasing of a specialty
        # ("general practice") rarely matches the panel's exact stored label
        # ("General Physician") exactly, so an equality/array-membership
        # check here would silently return nothing for real matches.
        query = query.filter(func.array_to_string(Provider.specialties, ',').ilike(f"%{specialty}%"))
    rows = query.order_by(Provider.name).limit(10).all()
    if specialty and not rows:
        # Fall back to the full clinician panel rather than a dead end — the
        # model can still offer real options instead of just reporting zero.
        rows = (
            ctx.db.query(Provider)
            .filter(Provider.tenant_id == ctx.tenant_id, Provider.is_active.is_(True), Provider.type == ProviderType.CLINICIAN)
            .order_by(Provider.name)
            .limit(10)
            .all()
        )
    return {
        "providers": [
            {"id": str(p.id), "name": p.name, "specialties": p.specialties, "type": p.type.value}
            for p in rows
        ]
    }


async def book_appointment(ctx: ToolContext, args: dict) -> dict:
    try:
        provider_id = uuid.UUID(args["provider_id"])
        scheduled_at = datetime.fromisoformat(args["scheduled_at"])
    except (KeyError, ValueError) as exc:
        return {"error": f"Invalid arguments: {exc}"}

    if scheduled_at.tzinfo is None:
        return {"error": "scheduled_at must include a timezone offset — ask the member to confirm the date/time and retry with one."}
    # The model only knows "now" from the date/time injected into the system
    # messages — without this check it will happily book a slot that has
    # already passed if it miscalculates a relative time like "today at 11am".
    if scheduled_at <= datetime.now(timezone.utc):
        return {"error": "That time has already passed. Ask the member for a future date/time and try again."}

    provider = ctx.db.query(Provider).filter(Provider.id == provider_id, Provider.tenant_id == ctx.tenant_id).first()
    if provider is None:
        return {"error": "Provider not found"}

    tenant = ctx.db.get(Tenant, ctx.tenant_id)
    adapter = get_adapter(tenant.adapter_key)
    appointment = await appointments_service.book_appointment(
        ctx.db,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        adapter=adapter,
        member_id=ctx.member.id,
        provider_id=provider_id,
        provider_external_ref=provider.external_ref,
        mode=AppointmentMode.TELEMEDICINE,
        scheduled_at=scheduled_at,
        reason=args.get("reason") or "Booked via wellness assistant",
        idempotency_key=str(uuid.uuid4()),
    )
    ctx.db.commit()
    return {"appointment_id": str(appointment.id), "status": appointment.status.value}


async def cancel_appointment(ctx: ToolContext, args: dict) -> dict:
    try:
        appointment_id = uuid.UUID(args["appointment_id"])
    except (KeyError, ValueError) as exc:
        return {"error": f"Invalid arguments: {exc}"}

    appointment = (
        ctx.db.query(Appointment)
        .filter(
            Appointment.id == appointment_id,
            Appointment.tenant_id == ctx.tenant_id,
            Appointment.member_id == ctx.member.id,  # hard scope — not the member's own appointment, refuse
        )
        .first()
    )
    if appointment is None:
        return {"error": "Appointment not found"}
    if appointment.status in (AppointmentStatus.CANCELLED, AppointmentStatus.COMPLETED):
        return {"error": f"Appointment is already {appointment.status.value}"}
    appointment.status = AppointmentStatus.CANCELLED
    ctx.db.flush()
    audit.record(
        ctx.db, tenant_id=ctx.tenant_id, actor_user_id=ctx.user_id,
        action="appointment.cancelled", resource_type="appointment", resource_id=str(appointment.id),
        context={"via": "wellness_assistant"},
    )
    ctx.db.commit()
    return {"appointment_id": str(appointment.id), "status": appointment.status.value}


def _recommendations(ctx: ToolContext, kind) -> dict:
    rows = (
        ctx.db.query(ClinicalRecommendation)
        .filter(
            ClinicalRecommendation.tenant_id == ctx.tenant_id,
            ClinicalRecommendation.member_id == ctx.member.id,
            ClinicalRecommendation.kind == kind,
        )
        .order_by(ClinicalRecommendation.created_at.desc())
        .limit(20)
        .all()
    )
    return {"items": [{"id": str(r.id), "details": r.details, "created_at": r.created_at.isoformat()} for r in rows]}


async def list_my_prescriptions(ctx: ToolContext, args: dict) -> dict:
    from app.models.consultation import RecommendationKind

    return _recommendations(ctx, RecommendationKind.PRESCRIPTION)


async def list_my_lab_tests(ctx: ToolContext, args: dict) -> dict:
    from app.models.consultation import RecommendationKind

    return _recommendations(ctx, RecommendationKind.LAB_TEST)


async def list_my_claims(ctx: ToolContext, args: dict) -> dict:
    rows = (
        ctx.db.query(Claim)
        .filter(Claim.tenant_id == ctx.tenant_id, Claim.member_id == ctx.member.id)
        .order_by(Claim.created_at.desc())
        .limit(20)
        .all()
    )
    return {"claims": [{"id": str(c.id), "status": c.status.value, "created_at": c.created_at.isoformat()} for c in rows]}


async def get_my_benefits(ctx: ToolContext, args: dict) -> dict:
    tenant = ctx.db.get(Tenant, ctx.tenant_id)
    adapter = get_adapter(tenant.adapter_key)
    records = await adapter.list_benefits(ctx.member.external_ref)
    return {"benefits": [r.__dict__ if hasattr(r, "__dict__") else r for r in records]}


# ---- wellbeing companion tools -------------------------------------------
# Each is scoped to ctx.member and gated on the member's separate profiling
# consent (WellbeingError "consent_required" is returned to the model so it
# can ask the member to turn on personalised support instead of guessing).

def _wb_guard(fn):
    async def wrapper(ctx: ToolContext, args: dict) -> dict:
        try:
            return await fn(ctx, args)
        except wellbeing_service.WellbeingError as exc:
            ctx.db.rollback()
            return {"error": str(exc)}
    return wrapper


@_wb_guard
async def get_my_wellbeing_profile(ctx: ToolContext, args: dict) -> dict:
    wellbeing_service.require_consent(ctx.db, ctx.tenant_id, ctx.member.id)
    return {"summary": wellbeing_service.context_summary(ctx.db, ctx.tenant_id, ctx.member.id)}


@_wb_guard
async def update_my_wellbeing_goals(ctx: ToolContext, args: dict) -> dict:
    areas = args.get("areas") or []
    goals = wellbeing_service.set_goals(ctx.db, ctx.tenant_id, ctx.member.id, [str(a) for a in areas])
    ctx.db.commit()
    return {"active_goals": [g.area for g in goals]}


@_wb_guard
async def save_wellbeing_checkin(ctx: ToolContext, args: dict) -> dict:
    checkin = wellbeing_service.save_checkin(
        ctx.db, ctx.tenant_id, ctx.member.id,
        mood=args.get("mood"), energy=args.get("energy"), sleep=args.get("sleep"), note=args.get("note"),
    )
    ctx.db.commit()
    return {"saved": True, "checkin_id": str(checkin.id)}


@_wb_guard
async def find_wellbeing_microsteps(ctx: ToolContext, args: dict) -> dict:
    items = wellbeing_service.find_microsteps(ctx.db, ctx.tenant_id, ctx.member.id, category=args.get("category"))
    if not items:
        return {"microsteps": [], "note": "No approved microsteps are available yet - do not invent one."}
    return {
        "microsteps": [
            {
                "intervention_id": str(i.id), "title": i.title, "description": i.description,
                "duration": i.duration_label or f"{i.duration_minutes} minutes",
                "follow_up_question": i.follow_up_question,
                "safety_notes": i.safety_notes or [],
            }
            for i in items
        ]
    }


@_wb_guard
async def record_intervention_feedback(ctx: ToolContext, args: dict) -> dict:
    raw_id = args.get("intervention_id")
    record = None
    if raw_id:
        try:
            intervention_id = uuid.UUID(raw_id)
        except ValueError as exc:
            return {"error": f"Invalid arguments: {exc}"}
        record = (
            ctx.db.query(MemberIntervention)
            .filter(
                MemberIntervention.tenant_id == ctx.tenant_id, MemberIntervention.member_id == ctx.member.id,
                MemberIntervention.intervention_id == intervention_id, MemberIntervention.status == "suggested",
            )
            .order_by(MemberIntervention.created_at.desc())
            .first()
        )
        if record is None:
            record = wellbeing_service.offer_microstep(ctx.db, ctx.tenant_id, ctx.member.id, intervention_id)
    else:
        record = wellbeing_service.latest_awaiting_reflection(ctx.db, ctx.tenant_id, ctx.member.id)
        if record is None:
            return {"error": "No recent microstep to attach this to - ask the member which one they mean, or treat it as general conversation."}
    wellbeing_service.record_feedback(
        ctx.db, ctx.tenant_id, ctx.member.id, record.id,
        status=args.get("status", ""), rating=args.get("rating"), feedback=args.get("feedback"),
    )
    ctx.db.commit()
    return {"saved": True}


@_wb_guard
async def get_my_wellbeing_progress(ctx: ToolContext, args: dict) -> dict:
    wellbeing_service.require_consent(ctx.db, ctx.tenant_id, ctx.member.id)
    return wellbeing_service.progress(ctx.db, ctx.tenant_id, ctx.member.id, days=7)


@_wb_guard
async def start_wellbeing_journey(ctx: ToolContext, args: dict) -> dict:
    from app.services import journeys_api

    journey = journeys_api.start(ctx.db, ctx.tenant_id, ctx.member.id, args.get("code", ""))
    ctx.db.commit()
    return {"started": True, "title": journeys_api.title(journey), "note": "Day 1 will appear in this chat within a minute."}


@_wb_guard
async def list_available_wellbeing_challenges(ctx: ToolContext, args: dict) -> dict:
    from app.services import challenges

    items = challenges.list_available(ctx.db, ctx.tenant_id, ctx.member.id)
    if not items:
        return {"challenges": [], "note": "No approved challenges are available - do not invent one."}
    return {"challenges": items}


@_wb_guard
async def join_wellbeing_challenge(ctx: ToolContext, args: dict) -> dict:
    from app.services import challenges

    result = challenges.join(ctx.db, ctx.tenant_id, ctx.member.id, args.get("code", ""))
    ctx.db.commit()
    return {"joined": True, "challenge": result}


@_wb_guard
async def log_challenge_progress(ctx: ToolContext, args: dict) -> dict:
    from app.services import challenges

    try:
        mc_id = uuid.UUID(args["member_challenge_id"])
    except (KeyError, ValueError) as exc:
        return {"error": f"Invalid arguments: {exc}"}
    # queue_followup=False: this reply is already the live reaction (the prompt
    # tells the model to congratulate from this same result), so the async chat
    # follow-up that the UI/REST paths rely on would just duplicate it here.
    result = challenges.log_today(ctx.db, ctx.tenant_id, ctx.member.id, mc_id, queue_followup=False)
    ctx.db.commit()
    return result


@_wb_guard
async def get_my_rewards(ctx: ToolContext, args: dict) -> dict:
    from app.services import challenges, rewards

    wellbeing_service.require_consent(ctx.db, ctx.tenant_id, ctx.member.id)
    data = rewards.summary(ctx.db, ctx.tenant_id, ctx.member.id)
    data["active_challenges"] = challenges.my_challenges(ctx.db, ctx.tenant_id, ctx.member.id)
    ctx.db.commit()
    return data


async def request_human_support(ctx: ToolContext, args: dict) -> dict:
    request = await wellbeing_service.create_support_request(
        ctx.db, tenant_id=ctx.tenant_id, member=ctx.member, conversation_id=ctx.conversation_id,
        reason=args.get("reason") or "", urgency=args.get("urgency") or "routine",
    )
    ctx.db.commit()
    return {
        "request_id": str(request.id), "status": request.status, "urgency": request.urgency,
        "respond_by": request.due_by.isoformat(),
        "message_for_member": "A person on the support team has been notified and will respond by the time shown.",
    }


@_wb_guard
async def submit_weekly_reflection(ctx: ToolContext, args: dict) -> dict:
    row = wellbeing_service.submit_weekly_reflection(
        ctx.db, ctx.tenant_id, ctx.member.id,
        went_well=args.get("went_well"), found_difficult=args.get("found_difficult"),
        focus_next=args.get("focus_next"), skip=bool(args.get("skip")),
    )
    ctx.db.commit()
    return {"saved": True, "week_start": row.week_start}


TOOL_IMPLEMENTATIONS = {
    "list_my_appointments": list_my_appointments,
    "find_doctors": find_doctors,
    "book_appointment": book_appointment,
    "cancel_appointment": cancel_appointment,
    "list_my_prescriptions": list_my_prescriptions,
    "list_my_lab_tests": list_my_lab_tests,
    "list_my_claims": list_my_claims,
    "get_my_benefits": get_my_benefits,
    "get_my_wellbeing_profile": get_my_wellbeing_profile,
    "update_my_wellbeing_goals": update_my_wellbeing_goals,
    "save_wellbeing_checkin": save_wellbeing_checkin,
    "find_wellbeing_microsteps": find_wellbeing_microsteps,
    "record_intervention_feedback": record_intervention_feedback,
    "submit_weekly_reflection": submit_weekly_reflection,
    "get_my_wellbeing_progress": get_my_wellbeing_progress,
    "start_wellbeing_journey": start_wellbeing_journey,
    "list_available_wellbeing_challenges": list_available_wellbeing_challenges,
    "join_wellbeing_challenge": join_wellbeing_challenge,
    "log_challenge_progress": log_challenge_progress,
    "get_my_rewards": get_my_rewards,
    "request_human_support": request_human_support,
}
