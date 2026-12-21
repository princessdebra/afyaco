"""Non-monetary points, gentle streaks and badges.

Design rules (see docs/wellness-chatbot.md):
- Points reward EFFORT the member recorded (a check-in, a step they said they
  tried, a challenge day they confirmed) - never health outcomes, scores or
  claims data, so nobody is rewarded or penalised for being unwell.
- Every award is idempotent (dedupe_key) and capped per day, so double-taps,
  retries and farming do nothing.
- Badges are DERIVED from recorded data at read time, never stored, so they
  cannot drift out of sync or be granted by the model.
- No leaderboards, no sharing with the insurer, no redemption yet.
"""
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.wellbeing import (
    MemberChallenge, MemberChallengeLog, MemberIntervention, PointsLedger, WellbeingCheckIn, WellbeingJourney,
)

EAT = timezone(timedelta(hours=3))

POINTS = {"checkin": 5, "microstep": 5, "challenge_day": 10, "challenge_done": 50, "journey_done": 40}
MICROSTEP_DAILY_CAP = 3


def _now() -> datetime:
    return datetime.now(timezone.utc)


def today_eat() -> date:
    return _now().astimezone(EAT).date()


def award(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, reason: str, dedupe_key: str) -> int:
    """Returns the points actually awarded (0 if it was a duplicate or capped)."""
    points = POINTS[reason]
    if db.query(PointsLedger.id).filter(PointsLedger.dedupe_key == dedupe_key).first():
        return 0
    if reason == "microstep":
        start = _now().astimezone(EAT).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        used = (
            db.query(func.count(PointsLedger.id))
            .filter(PointsLedger.tenant_id == tenant_id, PointsLedger.member_id == member_id,
                    PointsLedger.reason == "microstep", PointsLedger.created_at >= start)
            .scalar()
        )
        if used >= MICROSTEP_DAILY_CAP:
            return 0
    try:
        with db.begin_nested():
            db.add(PointsLedger(tenant_id=tenant_id, member_id=member_id, points=points, reason=reason, dedupe_key=dedupe_key))
            db.flush()
    except IntegrityError:
        return 0  # lost a race with an identical award
    return points


def total_points(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> int:
    return int(
        db.query(func.coalesce(func.sum(PointsLedger.points), 0))
        .filter(PointsLedger.tenant_id == tenant_id, PointsLedger.member_id == member_id)
        .scalar()
    )


def _active_days(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> set[date]:
    days: set[date] = set()
    for (ts,) in db.query(WellbeingCheckIn.created_at).filter(WellbeingCheckIn.tenant_id == tenant_id, WellbeingCheckIn.member_id == member_id):
        days.add(ts.astimezone(EAT).date())
    for (ts,) in db.query(MemberIntervention.responded_at).filter(
        MemberIntervention.tenant_id == tenant_id, MemberIntervention.member_id == member_id,
        MemberIntervention.status == "tried", MemberIntervention.responded_at.isnot(None),
    ):
        days.add(ts.astimezone(EAT).date())
    rows = (
        db.query(MemberChallengeLog.day)
        .join(MemberChallenge, MemberChallenge.id == MemberChallengeLog.member_challenge_id)
        .filter(MemberChallenge.tenant_id == tenant_id, MemberChallenge.member_id == member_id)
    )
    for (d,) in rows:
        days.add(date.fromisoformat(d))
    return days


def compute_streaks(days: set[date], today: date) -> tuple[int, int]:
    """(current, best). Current counts back from today, or from yesterday if
    today has nothing yet, so a streak is only broken after a whole missed day
    - it never resets mid-day."""
    if not days:
        return 0, 0
    best = run = 0
    prev = None
    for d in sorted(days):
        run = run + 1 if prev is not None and (d - prev).days == 1 else 1
        best = max(best, run)
        prev = d
    cursor = today if today in days else today - timedelta(days=1)
    current = 0
    while cursor in days:
        current += 1
        cursor -= timedelta(days=1)
    return current, best


BADGES = [
    ("first_checkin", "First check-in", "Completed your first check-in."),
    ("steps_5", "Five small steps", "Tried five microsteps."),
    ("streak_7", "Seven active days in a row", "Recorded something on seven days running."),
    ("challenge_done", "Challenge complete", "Completed a challenge."),
    ("journey_done", "Journey complete", "Finished a 7-day journey."),
]


def summary(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> dict:
    days = _active_days(db, tenant_id, member_id)
    current, best = compute_streaks(days, today_eat())
    checkins = db.query(func.count(WellbeingCheckIn.id)).filter(WellbeingCheckIn.tenant_id == tenant_id, WellbeingCheckIn.member_id == member_id).scalar()
    tried = db.query(func.count(MemberIntervention.id)).filter(
        MemberIntervention.tenant_id == tenant_id, MemberIntervention.member_id == member_id, MemberIntervention.status == "tried").scalar()
    done_challenges = db.query(func.count(MemberChallenge.id)).filter(
        MemberChallenge.tenant_id == tenant_id, MemberChallenge.member_id == member_id, MemberChallenge.status == "completed").scalar()
    done_journeys = db.query(func.count(WellbeingJourney.id)).filter(
        WellbeingJourney.tenant_id == tenant_id, WellbeingJourney.member_id == member_id, WellbeingJourney.status == "completed").scalar()
    earned = {
        "first_checkin": checkins >= 1, "steps_5": tried >= 5, "streak_7": best >= 7,
        "challenge_done": done_challenges >= 1, "journey_done": done_journeys >= 1,
    }
    recent = (
        db.query(PointsLedger).filter(PointsLedger.tenant_id == tenant_id, PointsLedger.member_id == member_id)
        .order_by(PointsLedger.created_at.desc()).limit(10).all()
    )
    return {
        "points": total_points(db, tenant_id, member_id),
        "streak_days": current,
        "best_streak_days": best,
        "badges": [{"code": c, "title": t, "description": d, "earned": earned[c]} for c, t, d in BADGES],
        "recent": [{"points": r.points, "reason": r.reason, "at": r.created_at.isoformat()} for r in recent],
    }
