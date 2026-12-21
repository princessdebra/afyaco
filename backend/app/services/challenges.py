"""Wellbeing challenges: a member joins an approved challenge, confirms each
day they did it (or a saved check-in counts, for check-in challenges), and
completes it by logging `target_days` days inside the window. Only member-
confirmed days count and each calendar day (EAT) counts once."""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.wellbeing import MemberChallenge, MemberChallengeLog, WellbeingChallenge
from app.services import engagement, rewards
from app.services import wellbeing as wellbeing_service
from app.services.wellbeing import WellbeingError

MAX_ACTIVE = 2  # more than this is overwhelming, not motivating


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _window_end(mc: MemberChallenge, ch: WellbeingChallenge) -> datetime:
    return mc.start_date + timedelta(days=ch.duration_days)


def _logged(db: Session, mc: MemberChallenge) -> int:
    return db.query(MemberChallengeLog).filter(MemberChallengeLog.member_challenge_id == mc.id).count()


def _logged_on(db: Session, mc: MemberChallenge, iso_day: str) -> bool:
    return (
        db.query(MemberChallengeLog.id)
        .filter(MemberChallengeLog.member_challenge_id == mc.id, MemberChallengeLog.day == iso_day)
        .first() is not None
    )


def _logged_today(db: Session, mc: MemberChallenge) -> bool:
    return _logged_on(db, mc, rewards.today_eat().isoformat())


def _logged_yesterday(db: Session, mc: MemberChallenge) -> bool:
    return _logged_on(db, mc, (rewards.today_eat() - timedelta(days=1)).isoformat())


def refresh(db: Session, mc: MemberChallenge, ch: WellbeingChallenge) -> MemberChallenge:
    """Lazily closes a challenge whose window has passed without completion.
    'ended' is neutral wording on purpose - nobody has 'failed'."""
    if mc.status == "active" and _now() >= _window_end(mc, ch):
        mc.status = "ended"
        db.flush()
    return mc


def day_activity(ch: WellbeingChallenge, day: int) -> str | None:
    """The catalogue's activity for this day of the challenge, if it has a plan."""
    for entry in (ch.daily_plan or []):
        if entry.get("day") == day:
            return entry.get("activity")
    return None


def out(db: Session, mc: MemberChallenge, ch: WellbeingChallenge) -> dict:
    refresh(db, mc, ch)
    day = max(1, min(ch.duration_days, (_now() - mc.start_date).days + 1))
    return {
        "id": str(mc.id), "code": ch.code, "title": ch.title, "description": ch.description,
        "intro": ch.intro, "badge": ch.badge,
        "tracking": ch.tracking, "status": mc.status, "day": day, "duration_days": ch.duration_days,
        "logged_days": _logged(db, mc), "target_days": ch.target_days,
        "logged_today": _logged_today(db, mc), "safety_notes": ch.safety_notes or [],
        "today_activity": day_activity(ch, day),
        "daily_plan": ch.daily_plan or [],
    }


def _active(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> list[tuple[MemberChallenge, WellbeingChallenge]]:
    rows = (
        db.query(MemberChallenge, WellbeingChallenge)
        .join(WellbeingChallenge, WellbeingChallenge.id == MemberChallenge.challenge_id)
        .filter(MemberChallenge.tenant_id == tenant_id, MemberChallenge.member_id == member_id, MemberChallenge.status == "active")
        .all()
    )
    return [(mc, ch) for mc, ch in rows if refresh(db, mc, ch).status == "active"]


def _mine(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> list[tuple[MemberChallenge, WellbeingChallenge]]:
    """Active AND paused - what the member should still see and what counts
    toward MAX_ACTIVE, as distinct from _active() (running right now, eligible
    for daily nudges and automatic check-in logging)."""
    rows = (
        db.query(MemberChallenge, WellbeingChallenge)
        .join(WellbeingChallenge, WellbeingChallenge.id == MemberChallenge.challenge_id)
        .filter(MemberChallenge.tenant_id == tenant_id, MemberChallenge.member_id == member_id, MemberChallenge.status.in_(("active", "paused")))
        .all()
    )
    return [(mc, ch) for mc, ch in rows if refresh(db, mc, ch).status in ("active", "paused")]


def my_challenges(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> list[dict]:
    return [out(db, mc, ch) for mc, ch in _mine(db, tenant_id, member_id)]


def _attempted(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> set[uuid.UUID]:
    """Every challenge this member has ever joined, whatever the outcome - used
    to keep list_available() from re-offering one they just completed or left,
    as if it were a fresh option."""
    rows = db.query(MemberChallenge.challenge_id).filter(
        MemberChallenge.tenant_id == tenant_id, MemberChallenge.member_id == member_id,
    )
    return {r[0] for r in rows}


def list_available(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> list[dict]:
    """Approved challenges the member has never joined."""
    wellbeing_service.require_consent(db, tenant_id, member_id)
    joined = _attempted(db, tenant_id, member_id)
    rows = (
        db.query(WellbeingChallenge)
        .filter(WellbeingChallenge.tenant_id == tenant_id, WellbeingChallenge.approval_status == "approved")
        .order_by(WellbeingChallenge.area, WellbeingChallenge.title)
        .all()
    )
    return [
        {
            "code": c.code, "title": c.title, "description": c.description, "intro": c.intro,
            "area": c.area, "tracking": c.tracking, "difficulty": c.difficulty, "badge": c.badge,
            "duration_days": c.duration_days, "target_days": c.target_days, "safety_notes": c.safety_notes or [],
            "daily_plan": c.daily_plan or [],
        }
        for c in rows if c.id not in joined
    ]


def join(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, code: str) -> dict:
    profile = wellbeing_service.require_consent(db, tenant_id, member_id)
    ch = db.query(WellbeingChallenge).filter(WellbeingChallenge.tenant_id == tenant_id, WellbeingChallenge.code == code).first()
    if ch is None or ch.approval_status != "approved":
        raise WellbeingError("That challenge is not available")
    ongoing = _mine(db, tenant_id, member_id)  # active + paused both count toward the limit
    if any(c.id == ch.id for _mc, c in ongoing):
        raise WellbeingError("The member has already joined this challenge")
    if len(ongoing) >= MAX_ACTIVE:
        raise WellbeingError(f"Only {MAX_ACTIVE} challenges at a time - finish, leave or pause one first")
    mc = MemberChallenge(tenant_id=tenant_id, member_id=member_id, challenge_id=ch.id, status="active", start_date=engagement.eat_midnight())
    db.add(mc)
    db.flush()
    engagement.schedule_challenge_checkin(db, mc, profile.reminder_hour)
    if ch.tracking == "checkin" and wellbeing_service.checked_in_today(db, tenant_id, member_id):
        _log(db, mc, ch, "checkin")  # today's existing check-in already counts
    return out(db, mc, ch)


def _log(db: Session, mc: MemberChallenge, ch: WellbeingChallenge, source: str, *, queue_followup: bool = True) -> dict:
    """Logging happens from three places: the My Wellbeing page, the REST API,
    and the chatbot tool. Only the chatbot path has a live chat turn to react
    in (the model sees this function's return value immediately and replies
    in the same turn), so callers from that path pass queue_followup=False to
    skip the async chat message that the other two paths need - otherwise a
    chat-triggered log would get the same encouragement twice."""
    day = rewards.today_eat().isoformat()
    try:
        with db.begin_nested():
            db.add(MemberChallengeLog(tenant_id=mc.tenant_id, member_challenge_id=mc.id, day=day, source=source))
            db.flush()
    except IntegrityError:
        return {"already_logged_today": True, "points": 0, "completed": False}
    points = rewards.award(db, mc.tenant_id, mc.member_id, "challenge_day", f"cday:{mc.id}:{day}")
    completed = False
    if _logged(db, mc) >= ch.target_days and mc.status == "active":
        mc.status, mc.completed_at = "completed", _now()
        points += rewards.award(db, mc.tenant_id, mc.member_id, "challenge_done", f"cdone:{mc.id}")
        completed = True
        if queue_followup:
            engagement.enqueue(
                db, tenant_id=mc.tenant_id, member_id=mc.member_id, kind="challenge_completed",
                run_at=_now(), dedupe_key=f"completed:{mc.id}", payload={"mc_id": str(mc.id)},
            )
    elif queue_followup:
        # A short, same-day word of encouragement for every day logged, not
        # just the final one - separate from the once-a-day nudge the member
        # gets if they HAVEN'T logged yet (schedule_challenge_checkin).
        engagement.enqueue(
            db, tenant_id=mc.tenant_id, member_id=mc.member_id, kind="challenge_day_logged",
            run_at=_now(), dedupe_key=f"dayack:{mc.id}:{day}", payload={"mc_id": str(mc.id)},
        )
    db.flush()
    return {"already_logged_today": False, "points": points, "completed": completed}


def log_today(
    db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, member_challenge_id: uuid.UUID, *, queue_followup: bool = True,
) -> dict:
    """The member confirms they did it today. Only for self-report challenges.
    queue_followup=False is for the chatbot tool: the model already reacts in
    that same turn using this call's own return value, so the async chat
    follow-up (which would otherwise land ~60s later saying much the same
    thing) is skipped for that path only."""
    wellbeing_service.require_consent(db, tenant_id, member_id)
    row = (
        db.query(MemberChallenge, WellbeingChallenge)
        .join(WellbeingChallenge, WellbeingChallenge.id == MemberChallenge.challenge_id)
        .filter(MemberChallenge.id == member_challenge_id, MemberChallenge.tenant_id == tenant_id, MemberChallenge.member_id == member_id)
        .first()
    )
    if row is None:
        raise WellbeingError("Challenge not found")
    mc, ch = row
    refresh(db, mc, ch)
    if mc.status == "paused":
        raise WellbeingError("This challenge is paused - resume it first")
    if mc.status != "active":
        raise WellbeingError("This challenge is no longer active")
    if ch.tracking != "self_report":
        raise WellbeingError("This challenge counts automatically when you save a daily check-in")
    result = _log(db, mc, ch, "self_report", queue_followup=queue_followup)
    return {**result, "challenge": out(db, mc, ch)}


def on_checkin(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> None:
    """A saved check-in counts for check-in-tracked challenges."""
    for mc, ch in _active(db, tenant_id, member_id):
        if ch.tracking == "checkin":
            _log(db, mc, ch, "checkin")


def leave(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, member_challenge_id: uuid.UUID) -> dict:
    mc = (
        db.query(MemberChallenge)
        .filter(MemberChallenge.id == member_challenge_id, MemberChallenge.tenant_id == tenant_id, MemberChallenge.member_id == member_id)
        .first()
    )
    if mc is None:
        raise WellbeingError("Challenge not found")
    if mc.status in ("active", "paused"):
        mc.status = "left"  # its pending nudge job skips itself (handler checks status)
        db.flush()
    return {"id": str(mc.id), "status": mc.status}


def pause(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, member_challenge_id: uuid.UUID) -> dict:
    """Stops the daily nudge without losing any progress. No job needs
    cancelling: the nudge handler checks status == "active" on every run and
    simply stops rescheduling itself the moment that's false - the same
    mechanism leave() already relies on."""
    mc = db.query(MemberChallenge).filter(
        MemberChallenge.id == member_challenge_id, MemberChallenge.tenant_id == tenant_id, MemberChallenge.member_id == member_id,
    ).first()
    if mc is None:
        raise WellbeingError("Challenge not found")
    if mc.status != "active":
        raise WellbeingError("Only an active challenge can be paused")
    mc.status = "paused"
    mc.paused_at = _now()
    db.flush()
    return {"id": str(mc.id), "status": mc.status}


def resume(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, member_challenge_id: uuid.UUID) -> dict:
    """Shifts start_date forward by however long the challenge was paused, so
    the window (and 'day X of Y') picks up where the member left off rather
    than the pause counting against them - "you can pick up where you left
    off whenever you're ready", not a race against a clock that kept running."""
    row = (
        db.query(MemberChallenge, WellbeingChallenge)
        .join(WellbeingChallenge, WellbeingChallenge.id == MemberChallenge.challenge_id)
        .filter(MemberChallenge.id == member_challenge_id, MemberChallenge.tenant_id == tenant_id, MemberChallenge.member_id == member_id)
        .first()
    )
    if row is None:
        raise WellbeingError("Challenge not found")
    mc, ch = row
    if mc.status != "paused":
        raise WellbeingError("This challenge is not paused")
    if mc.paused_at is not None:
        mc.start_date = mc.start_date + (_now() - mc.paused_at)
    mc.status = "active"
    mc.paused_at = None
    db.flush()
    profile = wellbeing_service.get_profile(db, tenant_id, member_id)
    engagement.schedule_challenge_checkin(db, mc, profile.reminder_hour if profile else 8)
    return out(db, mc, ch)
