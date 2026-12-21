import uuid
from types import SimpleNamespace

import pytest

from app.api.v1.wellness import recommended_microsteps, try_microstep
from app.models.user import User, UserRole
from app.models.wellbeing import MemberIntervention, WellbeingIntervention
from app.services import wellbeing as wb

pytestmark = pytest.mark.asyncio


def _member_current(db, tenant, member):
    """A CurrentUser-like object whose user_id matches a real User row linked
    to this member, since the endpoints resolve the member via that row."""
    u = User(tenant_id=tenant.id, email=f"m-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.MEMBER,
             full_name="M", member_id=member.id)
    db.add(u)
    db.commit()
    return SimpleNamespace(tenant_id=tenant.id, user_id=u.id)


def _step(db, tenant, area="stress", status="approved"):
    row = WellbeingIntervention(
        tenant_id=tenant.id, code=f"s-{uuid.uuid4().hex[:6]}", category=area, title="Take a breathing break",
        description="d", approval_status=status, language="en",
    )
    db.add(row)
    db.commit()
    return row


async def test_recommended_returns_empty_without_consent_not_an_error(db, tenant, member):
    current = _member_current(db, tenant, member)
    assert recommended_microsteps(current=current, db=db) == []


async def test_recommended_returns_only_approved_items(db, tenant, member):
    current = _member_current(db, tenant, member)
    wb.give_profiling_consent(db, tenant.id, member.id)
    db.commit()
    approved = _step(db, tenant)
    _step(db, tenant, status="draft")
    out = recommended_microsteps(current=current, db=db)
    assert [o["id"] for o in out] == [str(approved.id)]
    assert out[0]["duration"] and out[0]["title"] == "Take a breathing break"


async def test_try_microstep_records_an_offer_and_marks_it_tried(db, tenant, member):
    current = _member_current(db, tenant, member)
    wb.give_profiling_consent(db, tenant.id, member.id)
    db.commit()
    step = _step(db, tenant)
    result = await try_microstep(step.id, current=current, db=db)
    assert result["status"] == "tried"
    row = db.query(MemberIntervention).filter(MemberIntervention.intervention_id == step.id).one()
    assert row.status == "tried" and row.helpful is None


async def test_try_microstep_refuses_without_consent(db, tenant, member):
    current = _member_current(db, tenant, member)
    step = _step(db, tenant)
    with pytest.raises(Exception):
        await try_microstep(step.id, current=current, db=db)
