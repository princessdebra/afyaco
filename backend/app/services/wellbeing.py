"""Deterministic business logic for the wellbeing companion.

Everything the assistant reports about a member's progress comes from here
(database rows), never from the model. All functions are scoped by
(tenant_id, member_id) supplied by the authenticated session.
"""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.member import Member
from app.models.notification import NotificationType
from app.models.user import User, UserRole
from app.models.wellbeing import (
    MicrostepIntention,
    WeeklyReflection,
    GOAL_AREAS,
    HumanSupportRequest,
    MemberIntervention,
    MemberWellbeingProfile,
    WellbeingCheckIn,
    WellbeingGoal,
    WellbeingIntervention,
)
from app.services import notifications as notification_service

URGENCIES = ("routine", "urgent")


class WellbeingError(Exception):
    """A rule violation the caller should surface to the member as-is."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---- profile & consent ----------------------------------------------------

def get_profile(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> MemberWellbeingProfile | None:
    return (
        db.query(MemberWellbeingProfile)
        .filter(MemberWellbeingProfile.tenant_id == tenant_id, MemberWellbeingProfile.member_id == member_id)
        .first()
    )


def has_profiling_consent(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> bool:
    profile = get_profile(db, tenant_id, member_id)
    return bool(profile and profile.profiling_consent_at)


def require_consent(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> MemberWellbeingProfile:
    profile = get_profile(db, tenant_id, member_id)
    if not (profile and profile.profiling_consent_at):
        raise WellbeingError("consent_required: the member has not agreed to personalised wellbeing support yet")
    return profile


def give_profiling_consent(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> MemberWellbeingProfile:
    profile = get_profile(db, tenant_id, member_id)
    if profile is None:
        profile = MemberWellbeingProfile(tenant_id=tenant_id, member_id=member_id)
        db.add(profile)
    profile.profiling_consent_at = _now()
    db.flush()
    return profile


def withdraw_profiling_consent(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, *, erase: bool) -> None:
    """Withdraws consent. With erase=True also deletes the member's profile,
    goals, check-ins and microstep history (the member's own request)."""
    from app.models.wellbeing import (
        EngagementJob, MemberChallenge, MemberChallengeLog, PointsLedger, WellbeingJourney,
    )
    from app.services import engagement

    profile = get_profile(db, tenant_id, member_id)
    if profile is None:
        return
    # Anything proactive stops immediately, whichever way consent is withdrawn.
    engagement.cancel_member_jobs(
        db, tenant_id, member_id,
        kinds=("checkin_reminder", "journey_step", "challenge_checkin", "challenge_day_logged", "challenge_completed"),
    )
    db.query(MemberChallenge).filter(
        MemberChallenge.tenant_id == tenant_id, MemberChallenge.member_id == member_id, MemberChallenge.status.in_(("active", "paused")),
    ).update({"status": "left"})
    db.query(WellbeingJourney).filter(
        WellbeingJourney.tenant_id == tenant_id, WellbeingJourney.member_id == member_id, WellbeingJourney.status == "active",
    ).update({"status": "stopped"})
    if erase:
        challenge_ids = [r[0] for r in db.query(MemberChallenge.id).filter(
            MemberChallenge.tenant_id == tenant_id, MemberChallenge.member_id == member_id)]
        if challenge_ids:
            db.query(MemberChallengeLog).filter(MemberChallengeLog.member_challenge_id.in_(challenge_ids)).delete(synchronize_session=False)
        for model in (WellbeingGoal, WellbeingCheckIn, MemberIntervention, WellbeingJourney, MemberChallenge, PointsLedger, MicrostepIntention, WeeklyReflection):
            db.query(model).filter(model.tenant_id == tenant_id, model.member_id == member_id).delete()
        db.query(EngagementJob).filter(
            EngagementJob.tenant_id == tenant_id, EngagementJob.member_id == member_id,
            EngagementJob.kind.in_(("checkin_reminder", "journey_step", "challenge_checkin", "challenge_day_logged", "challenge_completed")),
        ).delete(synchronize_session=False)
        db.delete(profile)
    else:
        profile.profiling_consent_at = None
        profile.reminders_consent_at = None
    db.flush()


# ---- goals ----------------------------------------------------------------

def set_goals(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, areas: list[str], note: str | None = None) -> list[WellbeingGoal]:
    require_consent(db, tenant_id, member_id)
    cleaned = []
    for area in areas:
        if area not in GOAL_AREAS:
            raise WellbeingError(f"Unknown goal area '{area}'. Valid areas: {', '.join(GOAL_AREAS)}")
        if area not in cleaned:
            cleaned.append(area)
    existing = {g.area: g for g in list_goals(db, tenant_id, member_id, active_only=False)}
    out = []
    for area in cleaned:
        goal = existing.get(area)
        if goal is None:
            goal = WellbeingGoal(tenant_id=tenant_id, member_id=member_id, area=area, note=note, status="active")
            db.add(goal)
        else:
            goal.status = "active"
            if note:
                goal.note = note
        out.append(goal)
    # This is the member's whole list, not an addition to it: anything they
    # deselected has to be dropped, or unticking a goal silently does nothing.
    for area, goal in existing.items():
        if area not in cleaned and goal.status == "active":
            goal.status = "dropped"
    db.flush()
    return out


def list_goals(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, active_only: bool = True) -> list[WellbeingGoal]:
    q = db.query(WellbeingGoal).filter(WellbeingGoal.tenant_id == tenant_id, WellbeingGoal.member_id == member_id)
    if active_only:
        q = q.filter(WellbeingGoal.status == "active")
    return q.order_by(WellbeingGoal.created_at).all()


def set_goal_status(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, goal_id: uuid.UUID, status: str) -> WellbeingGoal:
    if status not in ("active", "achieved", "dropped"):
        raise WellbeingError("status must be active, achieved or dropped")
    goal = (
        db.query(WellbeingGoal)
        .filter(WellbeingGoal.id == goal_id, WellbeingGoal.tenant_id == tenant_id, WellbeingGoal.member_id == member_id)
        .first()
    )
    if goal is None:
        raise WellbeingError("Goal not found")
    goal.status = status
    db.flush()
    return goal


# ---- check-ins ------------------------------------------------------------

def save_checkin(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, *, mood: int, energy: int, sleep: int, note: str | None = None) -> WellbeingCheckIn:
    require_consent(db, tenant_id, member_id)
    for name, value in (("mood", mood), ("energy", energy), ("sleep", sleep)):
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 5:
            raise WellbeingError(f"{name} must be a whole number from 1 to 5")
    checkin = WellbeingCheckIn(tenant_id=tenant_id, member_id=member_id, mood=mood, energy=energy, sleep=sleep, note=(note or None) and note[:500])
    db.add(checkin)
    db.flush()
    from app.services import challenges, rewards

    rewards.award(db, tenant_id, member_id, "checkin", f"checkin:{member_id}:{rewards.today_eat().isoformat()}")
    challenges.on_checkin(db, tenant_id, member_id)
    return checkin


def list_checkins(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, days: int = 30, limit: int = 60) -> list[WellbeingCheckIn]:
    since = _now() - timedelta(days=days)
    return (
        db.query(WellbeingCheckIn)
        .filter(WellbeingCheckIn.tenant_id == tenant_id, WellbeingCheckIn.member_id == member_id, WellbeingCheckIn.created_at >= since)
        .order_by(WellbeingCheckIn.created_at.desc())
        .limit(limit)
        .all()
    )


def checked_in_today(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> bool:
    # East Africa Time (UTC+3) day boundary - the member's "today".
    eat = timezone(timedelta(hours=3))
    start = _now().astimezone(eat).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    return (
        db.query(WellbeingCheckIn.id)
        .filter(WellbeingCheckIn.tenant_id == tenant_id, WellbeingCheckIn.member_id == member_id, WellbeingCheckIn.created_at >= start)
        .first()
        is not None
    )


# ---- microsteps -----------------------------------------------------------

MICROSTEP_COOLDOWN_DAYS = 3  # a recently tried/skipped step is deprioritised for this long, not forever


def find_microsteps(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, *, category: str | None = None, language: str = "en", limit: int = 3) -> list[WellbeingIntervention]:
    """Only APPROVED catalogue entries are ever returned. Prefers categories
    matching the member's active goals. A step tried or skipped in the last
    MICROSTEP_COOLDOWN_DAYS is temporarily deprioritised - never permanently
    removed, so a member can always come back to something later. A step the
    member previously said "helped" is, once its cooldown has passed, ranked
    ABOVE other goal-matched steps - recognising they may want to repeat it,
    rather than only ever surfacing something new."""
    require_consent(db, tenant_id, member_id)
    q = db.query(WellbeingIntervention).filter(
        WellbeingIntervention.tenant_id == tenant_id,
        WellbeingIntervention.approval_status == "approved",
        WellbeingIntervention.language == language,
    )
    if category:
        if category not in GOAL_AREAS:
            raise WellbeingError(f"Unknown category '{category}'. Valid: {', '.join(GOAL_AREAS)}")
        q = q.filter(WellbeingIntervention.category == category)
    rows = q.all()
    history = (
        db.query(MemberIntervention)
        .filter(MemberIntervention.tenant_id == tenant_id, MemberIntervention.member_id == member_id)
        .all()
    )
    cutoff = _now() - timedelta(days=MICROSTEP_COOLDOWN_DAYS)
    in_cooldown = {
        h.intervention_id for h in history
        if h.status in ("tried", "skipped") and (h.responded_at or h.created_at) >= cutoff
    }
    helped_before = {h.intervention_id for h in history if h.feedback_rating == "helped"}
    goal_areas = {g.area for g in list_goals(db, tenant_id, member_id)}

    def rank(item: WellbeingIntervention):
        return (
            item.id in in_cooldown,
            item.category not in goal_areas,
            item.id not in helped_before,
            item.duration_minutes,
        )

    rows = [r for r in sorted(rows, key=rank)]
    return rows[:limit]


def offer_microstep(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, intervention_id: uuid.UUID) -> MemberIntervention:
    require_consent(db, tenant_id, member_id)
    item = (
        db.query(WellbeingIntervention)
        .filter(WellbeingIntervention.id == intervention_id, WellbeingIntervention.tenant_id == tenant_id)
        .first()
    )
    if item is None or item.approval_status != "approved":
        raise WellbeingError("That microstep is not available")
    record = MemberIntervention(tenant_id=tenant_id, member_id=member_id, intervention_id=item.id, status="suggested")
    db.add(record)
    db.flush()
    return record


FEEDBACK_RATINGS = ("helped", "neutral", "not_helpful", "unsure")
_RATING_TO_HELPFUL = {"helped": True, "not_helpful": False, "neutral": None, "unsure": None}


def record_feedback(
    db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, record_id: uuid.UUID, *,
    status: str, helpful: bool | None = None, feedback: str | None = None, rating: str | None = None,
) -> MemberIntervention:
    """rating (optional) is the 4-option reflection - helped / neutral / not_helpful /
    unsure - and takes precedence over `helpful` when given, deriving it for
    older boolean-based code. Reflection is always optional: a caller may
    record status="tried" with no rating at all, same as before."""
    if status not in ("tried", "skipped"):
        raise WellbeingError("status must be 'tried' or 'skipped'")
    if rating is not None and rating not in FEEDBACK_RATINGS:
        raise WellbeingError(f"rating must be one of: {', '.join(FEEDBACK_RATINGS)}")
    record = (
        db.query(MemberIntervention)
        .filter(MemberIntervention.id == record_id, MemberIntervention.tenant_id == tenant_id, MemberIntervention.member_id == member_id)
        .first()
    )
    if record is None:
        raise WellbeingError("Microstep record not found")
    record.status = status
    record.feedback_rating = rating
    record.helpful = _RATING_TO_HELPFUL[rating] if rating is not None else helpful
    record.feedback = (feedback or None) and feedback[:500]
    record.responded_at = _now()
    db.flush()
    if status == "tried":
        from app.services import rewards

        rewards.award(db, tenant_id, member_id, "microstep", f"microstep:{record.id}")
    return record


def latest_awaiting_reflection(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> MemberIntervention | None:
    """The member's most recently tried microstep that has no reflection
    recorded yet - used when a reply in conversation describes how something
    went without naming an ID (which a natural reply never carries). Only
    looks at the last 2 days, so an old, unrelated "it helped" from weeks ago
    is never misattributed to whatever is being discussed now."""
    return (
        db.query(MemberIntervention)
        .filter(
            MemberIntervention.tenant_id == tenant_id, MemberIntervention.member_id == member_id,
            MemberIntervention.status == "tried", MemberIntervention.feedback_rating.is_(None),
            MemberIntervention.created_at >= _now() - timedelta(days=2),
        )
        .order_by(MemberIntervention.created_at.desc())
        .first()
    )


# ---- personal action plans (intentions) ------------------------------------

def set_intention(
    db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, intervention_id: uuid.UUID, *,
    frequency: str, preferred_time: str | None = None,
) -> MicrostepIntention:
    """The member's own stated plan - never read by any automated process to
    mark something done. One per (member, microstep); setting a new one
    replaces the old."""
    require_consent(db, tenant_id, member_id)
    frequency = (frequency or "").strip()
    if not frequency:
        raise WellbeingError("Please say how often, e.g. 'Mon, Wed, Fri' or 'Daily'")
    item = db.query(WellbeingIntervention).filter(
        WellbeingIntervention.id == intervention_id, WellbeingIntervention.tenant_id == tenant_id).first()
    if item is None or item.approval_status != "approved":
        raise WellbeingError("That microstep is not available")
    row = db.query(MicrostepIntention).filter(
        MicrostepIntention.tenant_id == tenant_id, MicrostepIntention.member_id == member_id,
        MicrostepIntention.intervention_id == intervention_id,
    ).first()
    if row is None:
        row = MicrostepIntention(tenant_id=tenant_id, member_id=member_id, intervention_id=intervention_id)
        db.add(row)
    row.frequency = frequency[:120]
    row.preferred_time = (preferred_time or None) and preferred_time[:80]
    row.status = "active"
    db.flush()
    return row


def list_intentions(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> list[tuple[MicrostepIntention, WellbeingIntervention]]:
    return (
        db.query(MicrostepIntention, WellbeingIntervention)
        .join(WellbeingIntervention, WellbeingIntervention.id == MicrostepIntention.intervention_id)
        .filter(
            MicrostepIntention.tenant_id == tenant_id, MicrostepIntention.member_id == member_id,
            MicrostepIntention.status == "active",
        )
        .order_by(MicrostepIntention.created_at.desc())
        .all()
    )


def delete_intention(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, intention_id: uuid.UUID) -> None:
    row = db.query(MicrostepIntention).filter(
        MicrostepIntention.id == intention_id, MicrostepIntention.tenant_id == tenant_id, MicrostepIntention.member_id == member_id,
    ).first()
    if row is None:
        raise WellbeingError("Plan not found")
    db.delete(row)
    db.flush()


# ---- weekly reflection ------------------------------------------------------

def _week_start(moment: datetime | None = None) -> str:
    """Monday of the current ISO week, East Africa Time, as an ISO date string."""
    from app.services import engagement

    local = (moment or _now()).astimezone(engagement.EAT)
    monday = local.date() - timedelta(days=local.weekday())
    return monday.isoformat()


def get_reflection_status(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> dict:
    require_consent(db, tenant_id, member_id)
    week = _week_start()
    existing = db.query(WeeklyReflection).filter(
        WeeklyReflection.tenant_id == tenant_id, WeeklyReflection.member_id == member_id, WeeklyReflection.week_start == week,
    ).first()
    return {
        "week_start": week,
        "due": existing is None,
        "existing": None if existing is None else {
            "went_well": existing.went_well, "found_difficult": existing.found_difficult,
            "focus_next": existing.focus_next, "skipped": existing.skipped,
        },
    }


def submit_weekly_reflection(
    db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, *,
    went_well: str | None = None, found_difficult: str | None = None, focus_next: str | None = None, skip: bool = False,
) -> WeeklyReflection:
    """Every field is optional and merges onto what's already there this week -
    a conversation naturally answers one question at a time across several
    messages, so a later call with only `focus_next` must not blank out a
    `went_well` given a moment earlier. Pass a field to set or change it;
    leave it out to keep whatever's already saved. Never more than one row
    per ISO week."""
    require_consent(db, tenant_id, member_id)
    week = _week_start()
    row = db.query(WeeklyReflection).filter(
        WeeklyReflection.tenant_id == tenant_id, WeeklyReflection.member_id == member_id, WeeklyReflection.week_start == week,
    ).first()
    if row is None:
        row = WeeklyReflection(tenant_id=tenant_id, member_id=member_id, week_start=week)
        db.add(row)
    if went_well is not None:
        row.went_well = (went_well.strip() or None) and went_well[:600]
    if found_difficult is not None:
        row.found_difficult = (found_difficult.strip() or None) and found_difficult[:600]
    if focus_next is not None:
        row.focus_next = (focus_next.strip() or None) and focus_next[:600]
    if skip:
        row.skipped = True
    db.flush()
    return row


# ---- progress (all figures from the database) -----------------------------

def progress(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, days: int = 7) -> dict:
    since = _now() - timedelta(days=days)
    checkins = list_checkins(db, tenant_id, member_id, days=days)
    offered = (
        db.query(MemberIntervention)
        .filter(MemberIntervention.tenant_id == tenant_id, MemberIntervention.member_id == member_id, MemberIntervention.created_at >= since)
        .all()
    )

    def avg(values):
        return round(sum(values) / len(values), 1) if values else None

    return {
        "period_days": days,
        "active_goals": [g.area for g in list_goals(db, tenant_id, member_id)],
        "checkins": len(checkins),
        "avg_mood": avg([c.mood for c in checkins]),
        "avg_energy": avg([c.energy for c in checkins]),
        "avg_sleep": avg([c.sleep for c in checkins]),
        "microsteps_suggested": len(offered),
        "microsteps_tried": sum(1 for o in offered if o.status == "tried"),
        "microsteps_helpful": sum(1 for o in offered if o.helpful is True),
        "checked_in_today": checked_in_today(db, tenant_id, member_id),
    }


def context_summary(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> str | None:
    """A short structured summary for the model's system context. Returned
    only when the member has given profiling consent. Contains self-reported
    wellbeing data only - never claims, prescriptions, lab results or
    appointment details."""
    profile = get_profile(db, tenant_id, member_id)
    if not (profile and profile.profiling_consent_at):
        return None
    goals = [g.area for g in list_goals(db, tenant_id, member_id)]
    last = list_checkins(db, tenant_id, member_id, days=14, limit=1)
    parts = [f"Active goals: {', '.join(goals) if goals else 'none set yet'}."]
    if profile.preferred_language:
        parts.append(f"Preferred language: {profile.preferred_language}.")
    if profile.communication_preference:
        parts.append(f"Communication preference: {profile.communication_preference}.")
    if profile.preferred_activities:
        parts.append(f"Preferred activities: {', '.join(profile.preferred_activities)}.")
    if last:
        c = last[0]
        parts.append(f"Most recent self-reported check-in ({c.created_at.date().isoformat()}): mood {c.mood}/5, energy {c.energy}/5, sleep {c.sleep}/5.")
    else:
        parts.append("No check-in recorded recently.")
    latest_reflection = (
        db.query(WeeklyReflection)
        .filter(WeeklyReflection.tenant_id == tenant_id, WeeklyReflection.member_id == member_id, WeeklyReflection.focus_next.isnot(None))
        .order_by(WeeklyReflection.week_start.desc())
        .first()
    )
    if latest_reflection:
        parts.append(f"In their last weekly reflection, they said they'd like to focus on: \"{latest_reflection.focus_next}\".")
    return " ".join(parts)


# ---- human support --------------------------------------------------------

def _responders(db: Session, tenant_id: uuid.UUID) -> list[User]:
    users = db.query(User).filter(User.tenant_id == tenant_id, User.crisis_responder.is_(True)).all()
    if users:
        return users
    return db.query(User).filter(User.tenant_id == tenant_id, User.role == UserRole.TENANT_ADMIN).all()


async def create_support_request(
    db: Session, *, tenant_id: uuid.UUID, member: Member, conversation_id: uuid.UUID | None, reason: str, urgency: str,
) -> HumanSupportRequest:
    urgency = urgency if urgency in URGENCIES else "routine"
    minutes = settings.support_sla_urgent_minutes if urgency == "urgent" else settings.support_sla_routine_minutes
    request = HumanSupportRequest(
        tenant_id=tenant_id, member_id=member.id, conversation_id=conversation_id,
        urgency=urgency, reason=(reason or "Member asked to speak to a person")[:500],
        status="open", due_by=_now() + timedelta(minutes=minutes),
    )
    db.add(request)
    db.flush()
    from app.services import engagement

    engagement.schedule_support_escalation(db, request)  # nobody picked it up in time -> wider alert
    # Minimum necessary information in the notification: no member name, no
    # transcript - staff open the case to see who it is and what was asked.
    for user in _responders(db, tenant_id):
        await notification_service.notify(
            db, tenant_id=tenant_id, user_id=user.id, type=NotificationType.WELLNESS_SUPPORT,
            title="Urgent member support request" if urgency == "urgent" else "Member support request",
            body=f"A member asked to speak to a person. Please respond within {minutes} minutes.",
            link="/provider/wellness-support",
        )
    return request


def accept_support_request(db: Session, tenant_id: uuid.UUID, request_id: uuid.UUID, user_id: uuid.UUID) -> HumanSupportRequest:
    request = (
        db.query(HumanSupportRequest)
        .filter(HumanSupportRequest.id == request_id, HumanSupportRequest.tenant_id == tenant_id)
        .first()
    )
    if request is None:
        raise WellbeingError("Request not found")
    if request.status == "open":
        request.status = "accepted"
        request.accepted_by = user_id
        request.accepted_at = _now()
        db.flush()
    return request


def resolve_support_request(db: Session, tenant_id: uuid.UUID, request_id: uuid.UUID, user_id: uuid.UUID) -> HumanSupportRequest:
    request = accept_support_request(db, tenant_id, request_id, user_id)
    request.status = "resolved"
    request.resolved_at = _now()
    db.flush()
    return request


def is_overdue(request: HumanSupportRequest) -> bool:
    return request.status == "open" and request.due_by < _now()
