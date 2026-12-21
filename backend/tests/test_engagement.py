import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core.db import SessionLocal
from app.models.notification import Notification, NotificationType
from app.models.user import User, UserRole
from app.models.wellbeing import (
    EngagementJob, HumanSupportRequest, MemberIntervention, WellbeingIntervention, WellbeingJourney,
)
from app.models.wellness import WellnessMessage
from app.services import engagement, journeys, journeys_api
from app.services import wellbeing as wb

pytestmark = pytest.mark.asyncio


# ---- pure scheduling maths (no database) -----------------------------------

def test_next_run_at_is_today_if_hour_still_ahead_in_eat():
    after = datetime(2026, 11, 19, 4, 0, tzinfo=timezone.utc)  # 07:00 EAT
    assert engagement.next_run_at(8, after) == datetime(2026, 11, 19, 5, 0, tzinfo=timezone.utc)  # 08:00 EAT


def test_next_run_at_rolls_to_tomorrow_if_hour_passed():
    after = datetime(2026, 11, 19, 6, 0, tzinfo=timezone.utc)  # 09:00 EAT
    assert engagement.next_run_at(8, after) == datetime(2026, 11, 20, 5, 0, tzinfo=timezone.utc)


def test_next_run_at_is_strictly_after():
    after = datetime(2026, 11, 19, 5, 0, tzinfo=timezone.utc)  # exactly 08:00 EAT
    assert engagement.next_run_at(8, after) == datetime(2026, 11, 20, 5, 0, tzinfo=timezone.utc)


def test_eat_midnight():
    moment = datetime(2026, 11, 19, 22, 30, tzinfo=timezone.utc)  # 01:30 EAT on the 20th
    assert engagement.eat_midnight(moment) == datetime(2026, 11, 19, 21, 0, tzinfo=timezone.utc)


# ---- helpers ----------------------------------------------------------------

def _user(db, tenant, member=None, role=UserRole.MEMBER, responder=False, chat_consent=True):
    u = User(
        tenant_id=tenant.id, email=f"u-{uuid.uuid4().hex[:8]}@t.test", password_hash="x", role=role, full_name="U",
        member_id=member.id if member else None, crisis_responder=responder,
        wellness_consent_at=datetime.now(timezone.utc) if chat_consent else None,
    )
    db.add(u)
    db.commit()
    return u


def _consent(db, tenant, member, reminders=False, hour=8):
    profile = wb.give_profiling_consent(db, tenant.id, member.id)
    if reminders:
        journeys_api.set_reminders(db, tenant.id, member.id, enabled=True, hour=hour)
    db.commit()
    return profile


def _approved(db, tenant, code, category="sleep", title=None):
    row = WellbeingIntervention(
        tenant_id=tenant.id, code=f"{code}-{uuid.uuid4().hex[:6]}", category=category, title=title or code,
        description=f"Do {code}.", approval_status="approved", language="en",
    )
    db.add(row)
    db.commit()
    return row


def _make_due(db, tenant_id, member_id=None):
    for j in db.query(EngagementJob).filter(EngagementJob.tenant_id == tenant_id, EngagementJob.status == "pending"):
        j.run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()


def _notes(db, user_id):
    db.expire_all()
    return db.query(Notification).filter(Notification.user_id == user_id).all()


# ---- scheduling & idempotency ----------------------------------------------

async def test_enqueue_is_idempotent(db, tenant, member):
    kw = dict(tenant_id=tenant.id, member_id=member.id, kind="checkin_reminder", run_at=datetime.now(timezone.utc), dedupe_key=f"k-{uuid.uuid4()}")
    assert engagement.enqueue(db, **kw) is not None
    assert engagement.enqueue(db, **kw) is None


async def test_concurrent_claims_never_hand_out_the_same_job(db, tenant, member):
    _user(db, tenant, member)
    _consent(db, tenant, member)
    engagement.enqueue(db, tenant_id=tenant.id, member_id=member.id, kind="checkin_reminder",
                       run_at=datetime.now(timezone.utc) - timedelta(minutes=1), dedupe_key=f"c-{uuid.uuid4()}")
    db.commit()
    first = engagement._claim(SessionLocal, 100)
    second = engagement._claim(SessionLocal, 100)
    assert set(first).isdisjoint(second)


# ---- daily check-in reminder -------------------------------------------------

async def test_checkin_reminder_is_generic_and_reschedules(db, tenant, member):
    user = _user(db, tenant, member)
    _consent(db, tenant, member, reminders=True)
    _make_due(db, tenant.id)
    await engagement.run_due_jobs(SessionLocal)
    notes = [n for n in _notes(db, user.id) if n.type == NotificationType.WELLNESS_REMINDER]
    assert len(notes) == 1
    text = (notes[0].title + " " + notes[0].body).lower()
    assert all(w not in text for w in ("sleep", "stress", "mood", "goal", "low", "anxious"))  # nothing sensitive
    pending = db.query(EngagementJob).filter(EngagementJob.member_id == member.id, EngagementJob.status == "pending", EngagementJob.kind == "checkin_reminder").count()
    assert pending == 1  # tomorrow's reminder


async def test_no_reminder_if_already_checked_in_today(db, tenant, member):
    user = _user(db, tenant, member)
    _consent(db, tenant, member, reminders=True)
    wb.save_checkin(db, tenant.id, member.id, mood=3, energy=3, sleep=3)
    db.commit()
    _make_due(db, tenant.id)
    await engagement.run_due_jobs(SessionLocal)
    assert [n for n in _notes(db, user.id) if n.type == NotificationType.WELLNESS_REMINDER] == []


async def test_consent_withdrawn_after_scheduling_sends_nothing(db, tenant, member):
    user = _user(db, tenant, member)
    _consent(db, tenant, member, reminders=True)
    profile = wb.get_profile(db, tenant.id, member.id)
    profile.reminders_consent_at = None  # withdrawn WITHOUT the cancel path, as a worst case
    db.commit()
    _make_due(db, tenant.id)
    await engagement.run_due_jobs(SessionLocal)
    assert [n for n in _notes(db, user.id) if n.type == NotificationType.WELLNESS_REMINDER] == []


async def test_turning_reminders_off_cancels_pending(db, tenant, member):
    _consent(db, tenant, member, reminders=True)
    journeys_api.set_reminders(db, tenant.id, member.id, enabled=False, hour=None)
    db.commit()
    pending = db.query(EngagementJob).filter(EngagementJob.member_id == member.id, EngagementJob.status == "pending").count()
    assert pending == 0


async def test_reminder_hour_is_validated(db, tenant, member):
    _consent(db, tenant, member)
    with pytest.raises(wb.WellbeingError):
        journeys_api.set_reminders(db, tenant.id, member.id, enabled=True, hour=3)


# ---- journeys -----------------------------------------------------------------

async def test_journey_requires_consent_and_only_one_active(db, tenant, member):
    with pytest.raises(wb.WellbeingError):
        journeys_api.start(db, tenant.id, member.id, "sleep_7day")
    _consent(db, tenant, member)
    journeys_api.start(db, tenant.id, member.id, "sleep_7day")
    db.commit()
    with pytest.raises(wb.WellbeingError):
        journeys_api.start(db, tenant.id, member.id, "stress_7day")
    with pytest.raises(wb.WellbeingError):
        journeys_api.start(db, tenant.id, member.id, "not-a-journey")


async def test_journey_schedules_seven_days_and_day_one_runs_now(db, tenant, member):
    _consent(db, tenant, member)
    j = journeys_api.start(db, tenant.id, member.id, "sleep_7day")
    db.commit()
    jobs = db.query(EngagementJob).filter(EngagementJob.member_id == member.id, EngagementJob.kind == "journey_step").order_by(EngagementJob.run_at).all()
    assert len(jobs) == 7
    assert jobs[0].run_at <= datetime.now(timezone.utc) + timedelta(seconds=5)
    assert all(b.run_at > a.run_at for a, b in zip(jobs, jobs[1:]))
    assert j.status == "active"


async def test_journey_posts_only_approved_steps_and_claims_nothing_unrecorded(db, tenant, member):
    user = _user(db, tenant, member)
    _consent(db, tenant, member, reminders=True)
    approved = _approved(db, tenant, "approved-sleep", title="Screens off early")
    db.add(WellbeingIntervention(tenant_id=tenant.id, code=f"draft-{uuid.uuid4().hex[:6]}", category="sleep", title="DRAFT STEP",
                                 description="x", approval_status="draft", language="en"))
    db.commit()
    journey = journeys_api.start(db, tenant.id, member.id, "sleep_7day")
    db.commit()

    async def run_day(day):
        db.expire_all()
        for job in db.query(EngagementJob).filter(EngagementJob.member_id == member.id, EngagementJob.kind == "journey_step", EngagementJob.status == "pending"):
            if job.payload["day"] == day:
                job.run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
        await engagement.run_due_jobs(SessionLocal)
        db.expire_all()
        return db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).order_by(WellnessMessage.created_at.desc()).first().content

    assert "day 1 of 7" in await run_day(0)
    step = await run_day(1)
    assert "Screens off early" in step and "DRAFT STEP" not in step
    followup = await run_day(2)
    assert "Were you able to try 'Screens off early'" in followup  # nothing recorded yet -> asks, doesn't assume
    assert "tried" not in followup.lower().replace("try 'screens", "")

    record = db.query(MemberIntervention).filter(MemberIntervention.member_id == member.id).one()
    wb.record_feedback(db, tenant.id, member.id, record.id, status="tried", helpful=True, feedback=None)
    db.commit()
    assert "helped" in await run_day(3)  # adapt: keep or change
    assert "1 small step" in await run_day(4)  # reinforce, from the recorded count
    reflect = await run_day(6)
    assert "Check-ins: 0" in reflect and "tried: 1" in reflect and "found helpful: 1" in reflect

    db.expire_all()
    assert db.get(WellbeingJourney, journey.id).status == "completed"
    reminders = [n for n in _notes(db, user.id) if n.type == NotificationType.WELLNESS_REMINDER]
    assert reminders and all("sleep" not in (n.title + n.body).lower() for n in reminders)


async def test_journey_without_any_approved_step_does_not_invent_one(db, tenant, member):
    _user(db, tenant, member)
    _consent(db, tenant, member)
    journeys_api.start(db, tenant.id, member.id, "stress_7day")
    db.commit()
    for job in db.query(EngagementJob).filter(EngagementJob.member_id == member.id, EngagementJob.kind == "journey_step"):
        if job.payload["day"] == 1:
            job.run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    texts = [m.content for m in db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id)]
    assert any("don't have an approved activity" in t for t in texts)


async def test_stopping_a_journey_cancels_its_remaining_days(db, tenant, member):
    _consent(db, tenant, member)
    j = journeys_api.start(db, tenant.id, member.id, "sleep_7day")
    db.commit()
    journeys_api.stop(db, tenant.id, member.id, j.id)
    db.commit()
    assert db.query(EngagementJob).filter(EngagementJob.member_id == member.id, EngagementJob.status == "pending").count() == 0
    assert journeys.active_journey(db, tenant.id, member.id) is None


async def test_withdrawing_consent_stops_everything_and_erase_removes_it(db, tenant, member):
    _consent(db, tenant, member, reminders=True)
    journeys_api.start(db, tenant.id, member.id, "sleep_7day")
    db.commit()
    wb.withdraw_profiling_consent(db, tenant.id, member.id, erase=False)
    db.commit()
    assert db.query(EngagementJob).filter(EngagementJob.member_id == member.id, EngagementJob.status == "pending").count() == 0
    assert journeys.active_journey(db, tenant.id, member.id) is None

    _consent(db, tenant, member)
    journeys_api.start(db, tenant.id, member.id, "sleep_7day")
    db.commit()
    wb.withdraw_profiling_consent(db, tenant.id, member.id, erase=True)
    db.commit()
    assert db.query(EngagementJob).filter(EngagementJob.member_id == member.id).count() == 0
    assert db.query(WellbeingJourney).filter(WellbeingJourney.member_id == member.id).count() == 0


# ---- support-request escalation ------------------------------------------------

async def test_unanswered_support_request_escalates_to_admins_too(db, tenant, member):
    responder = _user(db, tenant, role=UserRole.INSURER_OPS, responder=True)
    admin = _user(db, tenant, role=UserRole.TENANT_ADMIN)
    req = await wb.create_support_request(db, tenant_id=tenant.id, member=member, conversation_id=None, reason="help", urgency="urgent")
    db.commit()
    req.due_by = datetime.now(timezone.utc) - timedelta(minutes=1)
    for j in db.query(EngagementJob).filter(EngagementJob.dedupe_key == f"escalate:{req.id}"):
        j.run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    assert db.get(HumanSupportRequest, req.id).escalated_at is not None
    for u in (responder, admin):
        assert any(n.title == "Overdue member support request" for n in _notes(db, u.id))


async def test_accepted_support_request_does_not_escalate(db, tenant, member):
    admin = _user(db, tenant, role=UserRole.TENANT_ADMIN)
    req = await wb.create_support_request(db, tenant_id=tenant.id, member=member, conversation_id=None, reason="help", urgency="routine")
    db.commit()
    wb.accept_support_request(db, tenant.id, req.id, admin.id)
    for j in db.query(EngagementJob).filter(EngagementJob.dedupe_key == f"escalate:{req.id}"):
        j.run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    assert db.get(HumanSupportRequest, req.id).escalated_at is None
    assert not any(n.title == "Overdue member support request" for n in _notes(db, admin.id))


# ---- failure handling ------------------------------------------------------------

async def test_failing_job_retries_with_backoff_then_fails(db, tenant, member, monkeypatch):
    async def boom(db_, job):
        raise RuntimeError("delivery down")

    monkeypatch.setitem(engagement.HANDLERS, "checkin_reminder", boom)
    job = engagement.enqueue(db, tenant_id=tenant.id, member_id=member.id, kind="checkin_reminder",
                             run_at=datetime.now(timezone.utc) - timedelta(minutes=1), dedupe_key=f"f-{uuid.uuid4()}")
    db.commit()
    jid = job.id
    for attempt in (1, 2, 3):
        db.expire_all()
        db.get(EngagementJob, jid).run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
        await engagement.run_due_jobs(SessionLocal)
        db.expire_all()
        row = db.get(EngagementJob, jid)
        assert row.attempts == attempt and "delivery down" in row.last_error
        if attempt < 3:
            assert row.status == "pending" and row.run_at > datetime.now(timezone.utc)
    assert row.status == "failed"


async def test_crashed_running_job_is_recovered(db, tenant, member):
    job = engagement.enqueue(db, tenant_id=tenant.id, member_id=member.id, kind="checkin_reminder",
                             run_at=datetime.now(timezone.utc) - timedelta(hours=1), dedupe_key=f"s-{uuid.uuid4()}")
    job.status = "running"
    job.updated_at = datetime.now(timezone.utc) - timedelta(minutes=30)
    db.commit()
    jid = job.id
    ids = engagement._claim(SessionLocal, 100)
    assert jid in ids
