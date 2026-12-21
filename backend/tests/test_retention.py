import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models.audit import AuditLog
from app.models.user import User, UserRole
from app.models.wellbeing import HumanSupportRequest
from app.models.wellness import (
    CrisisFlag, WellnessConversation, WellnessConversationStatus, WellnessMessage, WellnessMessageRole,
)
from app.services import retention

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
DAYS = 30


def ago(days):
    return NOW - timedelta(days=days)


def _conv(db, tenant, member, status=WellnessConversationStatus.ACTIVE):
    c = WellnessConversation(tenant_id=tenant.id, member_id=member.id, status=status)
    db.add(c)
    db.commit()
    return c


def _msg(db, tenant, conv, text, when):
    m = WellnessMessage(tenant_id=tenant.id, conversation_id=conv.id, role=WellnessMessageRole.MEMBER, content=text, created_at=when)
    db.add(m)
    db.commit()
    return m


def _flag(db, tenant, conv, member, flagged_days_ago, acked_days_ago=None, reason="keyword match: 'nataka kufa'", hold=False):
    user = None
    if acked_days_ago is not None:
        user = User(tenant_id=tenant.id, email=f"r-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.TENANT_ADMIN, full_name="R")
        db.add(user)
        db.flush()
    f = CrisisFlag(
        tenant_id=tenant.id, conversation_id=conv.id, member_id=member.id, reason=reason, flagged_at=ago(flagged_days_ago),
        acknowledged_at=ago(acked_days_ago) if acked_days_ago is not None else None,
        acknowledged_by=user.id if user else None, legal_hold=hold,
    )
    db.add(f)
    db.commit()
    return f


def _texts(db, conv):
    db.expire_all()
    return sorted(m.content for m in db.query(WellnessMessage).filter(WellnessMessage.conversation_id == conv.id))


# ---- eligibility -------------------------------------------------------------------

async def test_acknowledged_and_old_is_purged_but_later_messages_survive(db, tenant, member):
    conv = _conv(db, tenant, member)
    _msg(db, tenant, conv, "before", ago(80))
    _msg(db, tenant, conv, "crisis", ago(70))
    _msg(db, tenant, conv, "after-ack", ago(10))
    flag = _flag(db, tenant, conv, member, flagged_days_ago=70, acked_days_ago=60)
    report = retention.sweep(db, tenant_id=tenant.id, enforce=True, now=NOW, days=DAYS)
    db.commit()
    assert _texts(db, conv) == ["after-ack"]
    assert report[tenant.id]["messages"] == 2 and report[tenant.id]["conversations"] == 1
    db.expire_all()
    flag = db.get(CrisisFlag, flag.id)
    assert flag.transcript_purged_at is not None
    assert "nataka" not in flag.reason and flag.reason.startswith("keyword")  # content scrubbed, source kept


async def test_not_purged_before_the_retention_period(db, tenant, member):
    conv = _conv(db, tenant, member)
    _msg(db, tenant, conv, "crisis", ago(20))
    _flag(db, tenant, conv, member, flagged_days_ago=20, acked_days_ago=10)  # only 10 days since ack, period is 30
    retention.sweep(db, tenant_id=tenant.id, enforce=True, now=NOW, days=DAYS)
    assert _texts(db, conv) == ["crisis"]


async def test_never_purged_while_unacknowledged(db, tenant, member):
    conv = _conv(db, tenant, member)
    _msg(db, tenant, conv, "crisis", ago(400))
    _flag(db, tenant, conv, member, flagged_days_ago=400, acked_days_ago=None)
    report = retention.sweep(db, tenant_id=tenant.id, enforce=True, now=NOW, days=DAYS)
    assert _texts(db, conv) == ["crisis"]
    assert report[tenant.id]["unreviewed_flags"] == 1  # surfaced instead of silently kept


async def test_one_unacknowledged_flag_blocks_the_whole_conversation(db, tenant, member):
    conv = _conv(db, tenant, member)
    _msg(db, tenant, conv, "old", ago(300))
    _flag(db, tenant, conv, member, flagged_days_ago=300, acked_days_ago=280)
    _flag(db, tenant, conv, member, flagged_days_ago=5, acked_days_ago=None)  # a newer, open case
    retention.sweep(db, tenant_id=tenant.id, enforce=True, now=NOW, days=DAYS)
    assert _texts(db, conv) == ["old"]


async def test_legal_hold_blocks_purge(db, tenant, member):
    conv = _conv(db, tenant, member)
    _msg(db, tenant, conv, "crisis", ago(300))
    _flag(db, tenant, conv, member, flagged_days_ago=300, acked_days_ago=290, hold=True)
    report = retention.sweep(db, tenant_id=tenant.id, enforce=True, now=NOW, days=DAYS)
    assert _texts(db, conv) == ["crisis"] and report[tenant.id]["held"] == 1


async def test_open_support_request_blocks_purge(db, tenant, member):
    conv = _conv(db, tenant, member)
    _msg(db, tenant, conv, "crisis", ago(300))
    _flag(db, tenant, conv, member, flagged_days_ago=300, acked_days_ago=290)
    req = HumanSupportRequest(tenant_id=tenant.id, member_id=member.id, conversation_id=conv.id, reason="help me", status="open", due_by=ago(299))
    db.add(req)
    db.commit()
    retention.sweep(db, tenant_id=tenant.id, enforce=True, now=NOW, days=DAYS)
    assert _texts(db, conv) == ["crisis"]
    req.status, req.resolved_at = "resolved", ago(295)
    db.commit()
    retention.sweep(db, tenant_id=tenant.id, enforce=True, now=NOW, days=DAYS)
    assert _texts(db, conv) == []
    db.expire_all()
    assert db.get(HumanSupportRequest, req.id).reason == retention.SCRUBBED_REQUEST


async def test_dry_run_deletes_nothing_but_reports_and_audits(db, tenant, member):
    conv = _conv(db, tenant, member)
    _msg(db, tenant, conv, "crisis", ago(300))
    flag = _flag(db, tenant, conv, member, flagged_days_ago=300, acked_days_ago=290)
    report = retention.sweep(db, tenant_id=tenant.id, enforce=False, now=NOW, days=DAYS)
    db.commit()
    assert report[tenant.id]["messages"] == 1
    assert _texts(db, conv) == ["crisis"]
    db.expire_all()
    assert db.get(CrisisFlag, flag.id).transcript_purged_at is None
    entry = db.query(AuditLog).filter(AuditLog.tenant_id == tenant.id, AuditLog.action == "wellness.retention.dry_run").one()
    assert entry.context["messages"] == 1 and entry.context["retention_days"] == DAYS


async def test_default_is_dry_run(db, tenant, member):
    from app.core.config import settings

    assert settings.wellness_retention_enforce is False  # destructive purge must be an explicit opt-in
    conv = _conv(db, tenant, member)
    _msg(db, tenant, conv, "crisis", ago(2000))
    _flag(db, tenant, conv, member, flagged_days_ago=2000, acked_days_ago=1990)
    retention.sweep(db, tenant_id=tenant.id, now=NOW, days=DAYS)  # enforce not passed
    assert _texts(db, conv) == ["crisis"]


async def test_purge_is_audited_and_idempotent(db, tenant, member):
    conv = _conv(db, tenant, member)
    _msg(db, tenant, conv, "crisis", ago(300))
    _flag(db, tenant, conv, member, flagged_days_ago=300, acked_days_ago=290)
    retention.sweep(db, tenant_id=tenant.id, enforce=True, now=NOW, days=DAYS)
    again = retention.sweep(db, tenant_id=tenant.id, enforce=True, now=NOW, days=DAYS)
    db.commit()
    assert again[tenant.id]["conversations"] == 0
    assert db.query(AuditLog).filter(AuditLog.tenant_id == tenant.id, AuditLog.action == "wellness.retention.purged").count() == 1


async def test_other_tenants_are_untouched(db, tenant, member):
    from app.models.member import Member, MemberStatus
    from app.models.tenant import Tenant, TenantKind

    other = Tenant(slug=f"o-{uuid.uuid4().hex[:6]}", name="Other", kind=TenantKind.MIP, adapter_key="stub")
    db.add(other)
    db.commit()
    om = Member(tenant_id=other.id, external_ref=f"M-{uuid.uuid4().hex[:6]}", full_name="O", is_principal=True,
                status=MemberStatus.ACTIVE, source="test", retrieved_at=NOW)
    db.add(om)
    db.commit()
    mine, theirs = _conv(db, tenant, member), _conv(db, other, om)
    for conv, t, m in ((mine, tenant, member), (theirs, other, om)):
        _msg(db, t, conv, "crisis", ago(300))
        _flag(db, t, conv, m, flagged_days_ago=300, acked_days_ago=290)
    retention.sweep(db, tenant_id=tenant.id, enforce=True, now=NOW, days=DAYS)
    assert _texts(db, mine) == [] and _texts(db, theirs) == ["crisis"]


async def test_old_resolved_support_request_text_is_scrubbed(db, tenant, member):
    req = HumanSupportRequest(tenant_id=tenant.id, member_id=member.id, reason="private detail", status="resolved",
                              due_by=ago(400), resolved_at=ago(300))
    db.add(req)
    db.commit()
    retention.sweep(db, tenant_id=tenant.id, enforce=True, now=NOW, days=DAYS)
    db.expire_all()
    assert db.get(HumanSupportRequest, req.id).reason == retention.SCRUBBED_REQUEST


def test_purge_after_reports_the_date_only_when_it_can_happen():
    def f(**kw):
        base = dict(acknowledged_at=None, legal_hold=False, transcript_purged_at=None)
        base.update(kw)
        return type("F", (), base)()

    assert retention.purge_after([f(acknowledged_at=ago(10))], 30) == ago(10) + timedelta(days=30)
    assert retention.purge_after([f()], 30) is None  # unacknowledged
    assert retention.purge_after([f(acknowledged_at=ago(10), legal_hold=True)], 30) is None
    assert retention.purge_after([f(acknowledged_at=ago(10), transcript_purged_at=ago(1))], 30) is None


# ---- member deletes their own chat history ---------------------------------------------

async def test_member_deletion_removes_plain_chats_and_keeps_flagged_ones(db, tenant, member, other_member):
    plain, flagged, theirs = _conv(db, tenant, member), _conv(db, tenant, member), _conv(db, tenant, other_member)
    for c in (plain, flagged, theirs):
        _msg(db, tenant, c, "hello", ago(1))
    _flag(db, tenant, flagged, member, flagged_days_ago=1)
    result = retention.delete_member_conversations(db, tenant.id, member.id)
    db.commit()
    assert result["deleted"] == 1 and result["retained"] == 1
    assert _texts(db, plain) == [] and db.get(WellnessConversation, plain.id) is None
    assert _texts(db, flagged) == ["hello"]  # safety record kept for the retention period
    assert db.get(WellnessConversation, flagged.id).status == WellnessConversationStatus.CLOSED  # but hidden from the member's chat
    assert _texts(db, theirs) == ["hello"]  # someone else's chat is never touched


async def test_member_deletion_unlinks_support_requests(db, tenant, member):
    conv = _conv(db, tenant, member)
    req = HumanSupportRequest(tenant_id=tenant.id, member_id=member.id, conversation_id=conv.id, reason="x", status="open", due_by=ago(-1))
    db.add(req)
    db.commit()
    retention.delete_member_conversations(db, tenant.id, member.id)
    db.commit()
    db.expire_all()
    assert db.get(HumanSupportRequest, req.id).conversation_id is None


# ---- scheduling -----------------------------------------------------------------------------

async def test_daily_sweep_is_scheduled_once_per_tenant(db, tenant):
    from app.models.wellbeing import EngagementJob
    from app.services import engagement

    engagement.schedule_retention_sweeps(db)
    engagement.schedule_retention_sweeps(db)  # idempotent
    db.commit()
    assert db.query(EngagementJob).filter(EngagementJob.tenant_id == tenant.id, EngagementJob.kind == "retention_sweep").count() == 1


async def test_acknowledging_a_case_acknowledges_every_open_flag_on_it(db, tenant, member):
    from types import SimpleNamespace

    from app.api.v1.wellness import acknowledge_crisis_flag

    conv = _conv(db, tenant, member)
    admin = User(tenant_id=tenant.id, email=f"a-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.TENANT_ADMIN, full_name="A")
    db.add(admin)
    db.commit()
    first = _flag(db, tenant, conv, member, flagged_days_ago=9)
    second = _flag(db, tenant, conv, member, flagged_days_ago=2)
    acknowledge_crisis_flag(conv.id, SimpleNamespace(tenant_id=tenant.id, user_id=admin.id), db)
    db.expire_all()
    assert db.get(CrisisFlag, first.id).acknowledged_at is not None
    assert db.get(CrisisFlag, second.id).acknowledged_at is not None
    assert retention.purge_after(db.query(CrisisFlag).filter(CrisisFlag.conversation_id == conv.id).all(), 30) is not None
