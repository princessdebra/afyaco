"""Start/stop/list journeys and manage reminder settings - shared by the REST
endpoints and the chatbot tool so both follow the same rules."""
import uuid
from datetime import timedelta

from sqlalchemy.orm import Session

from app.models.wellbeing import WellbeingJourney
from app.services import engagement, journeys
from app.services import wellbeing as wellbeing_service
from app.services.wellbeing import WellbeingError


def title(journey: WellbeingJourney) -> str:
    return journeys.JOURNEYS[journey.code]["title"]


def start(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, code: str) -> WellbeingJourney:
    profile = wellbeing_service.require_consent(db, tenant_id, member_id)
    if code not in journeys.JOURNEYS:
        raise WellbeingError(f"Unknown journey '{code}'. Available: {', '.join(journeys.JOURNEYS)}")
    if journeys.active_journey(db, tenant_id, member_id) is not None:
        raise WellbeingError("The member already has an active journey. Only one at a time.")
    journey = WellbeingJourney(
        tenant_id=tenant_id, member_id=member_id, code=code, status="active", start_date=engagement.eat_midnight(),
    )
    db.add(journey)
    db.flush()
    journeys.ensure_goal(db, journey)
    engagement.schedule_journey(db, journey, profile.reminder_hour)
    return journey


def stop(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, journey_id: uuid.UUID) -> WellbeingJourney:
    journey = (
        db.query(WellbeingJourney)
        .filter(WellbeingJourney.id == journey_id, WellbeingJourney.tenant_id == tenant_id, WellbeingJourney.member_id == member_id)
        .first()
    )
    if journey is None:
        raise WellbeingError("Journey not found")
    if journey.status == "active":
        journey.status = "stopped"
        engagement.cancel_member_jobs(db, tenant_id, member_id, kinds=("journey_step",))
        db.flush()
    return journey


def out(journey: WellbeingJourney) -> dict:
    from datetime import datetime, timezone

    return {
        "id": str(journey.id), "code": journey.code, "title": title(journey), "status": journey.status,
        "day": journeys.day_number(journey, datetime.now(timezone.utc)), "days": journeys.DAYS,
    }


def set_reminders(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, *, enabled: bool, hour: int | None) -> None:
    profile = wellbeing_service.require_consent(db, tenant_id, member_id)
    if hour is not None:
        if not isinstance(hour, int) or isinstance(hour, bool) or not 5 <= hour <= 21:
            raise WellbeingError("Reminder hour must be between 5 and 21 (East Africa Time)")
        profile.reminder_hour = hour
    if enabled:
        from datetime import datetime, timezone

        profile.reminders_consent_at = profile.reminders_consent_at or datetime.now(timezone.utc)
        # Hour may have changed: drop pending reminders so the next one uses the new time.
        engagement.cancel_member_jobs(db, tenant_id, member_id, kinds=("checkin_reminder",))
        db.flush()
        # cancelled rows keep their dedupe_key, so use a fresh keyed job
        run_at = engagement.next_run_at(profile.reminder_hour)
        engagement.enqueue(
            db, tenant_id=tenant_id, member_id=member_id, kind="checkin_reminder", run_at=run_at,
            dedupe_key=f"checkin:{member_id}:{run_at.astimezone(engagement.EAT).date().isoformat()}:{uuid.uuid4().hex[:6]}",
        )
    else:
        profile.reminders_consent_at = None
        engagement.cancel_member_jobs(db, tenant_id, member_id, kinds=("checkin_reminder",))
    db.flush()
