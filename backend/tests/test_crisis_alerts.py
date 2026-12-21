import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.core.db import SessionLocal
from app.models.notification import Notification, NotificationType
from app.models.user import User, UserRole
from app.models.wellbeing import EngagementJob
from app.models.wellness import CrisisFlag, WellnessConversation, WellnessConversationStatus
from app.services import engagement

pytestmark = pytest.mark.asyncio

TITLE = "Wellness case still unreviewed"


def _staff(db, tenant, role, responder=False):
    u = User(tenant_id=tenant.id, email=f"s-{uuid.uuid4().hex[:8]}@t.test", password_hash="x", role=role, full_name="Staff Name",
             crisis_responder=responder)
    db.add(u)
    db.commit()
    return u


def _flag(db, tenant, member, minutes_ago, acknowledged=False):
    conv = WellnessConversation(tenant_id=tenant.id, member_id=member.id, status=WellnessConversationStatus.CRISIS_FLAGGED)
    db.add(conv)
    db.flush()
    f = CrisisFlag(
        tenant_id=tenant.id, conversation_id=conv.id, member_id=member.id, reason="keyword match: 'secret phrase'",
        flagged_at=datetime.now(timezone.utc) - timedelta(minutes=minutes_ago),
    )
    if acknowledged:
        f.acknowledged_at = datetime.now(timezone.utc)
    db.add(f)
    db.commit()
    return f


def _alerts(db, user):
    db.expire_all()
    return [n for n in db.query(Notification).filter(Notification.user_id == user.id) if n.title == TITLE]


def _jobs(db, flag):
    db.expire_all()
    return db.query(EngagementJob).filter(EngagementJob.dedupe_key.like(f"crisisalert:{flag.id}:%")).all()


async def _run(limit=5000):
    return await engagement.run_due_jobs(SessionLocal, limit=limit)


def _make_due(db, flag):
    for j in _jobs(db, flag):
        if j.status == "pending":
            j.run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()


async def test_overdue_flag_alerts_responders_and_admins_with_generic_text(db, tenant, member):
    responder = _staff(db, tenant, UserRole.INSURER_OPS, responder=True)
    admin = _staff(db, tenant, UserRole.TENANT_ADMIN)
    bystander = _staff(db, tenant, UserRole.INSURER_OPS)  # ordinary ops: not authorised for wellness cases
    flag = _flag(db, tenant, member, minutes_ago=settings.crisis_unreviewed_alert_minutes + 60)
    engagement.schedule_unreviewed_crisis_alerts(db)
    db.commit()
    await _run()
    for u in (responder, admin):
        alerts = _alerts(db, u)
        assert len(alerts) == 1
        text = alerts[0].title + alerts[0].body
        assert member.full_name not in text and "secret phrase" not in text  # minimum necessary
        assert alerts[0].link == f"/provider/wellness-flags/{flag.conversation_id}"
    assert _alerts(db, bystander) == []


async def test_recent_flag_is_not_alerted_before_the_threshold(db, tenant, member):
    admin = _staff(db, tenant, UserRole.TENANT_ADMIN)
    flag = _flag(db, tenant, member, minutes_ago=2)
    engagement.schedule_unreviewed_crisis_alerts(db)
    db.commit()
    await _run()
    assert _alerts(db, admin) == []
    (job,) = _jobs(db, flag)
    assert job.status == "pending" and job.run_at > datetime.now(timezone.utc)


async def test_acknowledged_flags_are_never_scheduled(db, tenant, member):
    flag = _flag(db, tenant, member, minutes_ago=500, acknowledged=True)
    engagement.schedule_unreviewed_crisis_alerts(db)
    db.commit()
    assert _jobs(db, flag) == []


async def test_acknowledging_before_the_alert_fires_cancels_it(db, tenant, member):
    admin = _staff(db, tenant, UserRole.TENANT_ADMIN)
    flag = _flag(db, tenant, member, minutes_ago=settings.crisis_unreviewed_alert_minutes + 5)
    engagement.schedule_unreviewed_crisis_alerts(db)
    db.commit()
    flag = db.get(CrisisFlag, flag.id)
    flag.acknowledged_at = datetime.now(timezone.utc)
    db.commit()
    await _run()
    assert _alerts(db, admin) == []
    assert [j.status for j in _jobs(db, flag)] == ["skipped"]


async def test_scheduling_is_idempotent(db, tenant, member):
    flag = _flag(db, tenant, member, minutes_ago=100)
    engagement.schedule_unreviewed_crisis_alerts(db)
    engagement.schedule_unreviewed_crisis_alerts(db)
    db.commit()
    assert len(_jobs(db, flag)) == 1


async def test_repeats_hourly_until_acknowledged_then_stops_at_the_cap(db, tenant, member, monkeypatch):
    monkeypatch.setattr(settings, "crisis_unreviewed_max_alerts", 3)
    admin = _staff(db, tenant, UserRole.TENANT_ADMIN)
    flag = _flag(db, tenant, member, minutes_ago=settings.crisis_unreviewed_alert_minutes + 5)
    engagement.schedule_unreviewed_crisis_alerts(db)
    db.commit()
    for expected in (1, 2, 3):
        _make_due(db, flag)
        await _run()
        assert len(_alerts(db, admin)) == expected
    _make_due(db, flag)
    await _run()
    assert len(_alerts(db, admin)) == 3  # capped, no endless nagging
    assert db.get(CrisisFlag, flag.id).unreviewed_alerts == 3
    assert not [j for j in _jobs(db, flag) if j.status == "pending"]


async def test_acknowledging_mid_sequence_stops_the_repeats(db, tenant, member):
    admin = _staff(db, tenant, UserRole.TENANT_ADMIN)
    flag = _flag(db, tenant, member, minutes_ago=settings.crisis_unreviewed_alert_minutes + 5)
    engagement.schedule_unreviewed_crisis_alerts(db)
    db.commit()
    _make_due(db, flag)
    await _run()
    assert len(_alerts(db, admin)) == 1
    db.get(CrisisFlag, flag.id).acknowledged_at = datetime.now(timezone.utc)
    db.commit()
    _make_due(db, flag)
    await _run()
    assert len(_alerts(db, admin)) == 1


async def test_other_tenants_staff_are_not_alerted(db, tenant, member):
    from app.models.tenant import Tenant, TenantKind

    other = Tenant(slug=f"o-{uuid.uuid4().hex[:6]}", name="Other", kind=TenantKind.MIP, adapter_key="stub")
    db.add(other)
    db.commit()
    outsider = _staff(db, other, UserRole.TENANT_ADMIN)
    _staff(db, tenant, UserRole.TENANT_ADMIN)
    _flag(db, tenant, member, minutes_ago=200)
    engagement.schedule_unreviewed_crisis_alerts(db)
    db.commit()
    await _run()
    assert _alerts(db, outsider) == []
