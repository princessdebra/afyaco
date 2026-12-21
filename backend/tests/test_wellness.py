import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from app.models.appointment import Appointment, AppointmentMode, AppointmentStatus
from app.models.member import Member
from app.models.provider import Provider
from app.services import crisis_detection
from app.services.wellness_tools import ToolContext, cancel_appointment, list_my_appointments

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# Crisis-detection keyword pre-filter — deterministic, no live LLM needed.
# This is layer 1 of 2 (see app/services/crisis_detection.py); the gateway
# classifier is layer 2 and is exercised only by the manual live-check script.
# ---------------------------------------------------------------------------

CRISIS_PHRASES = [
    "I want to kill myself",
    "I'm thinking about suicide",
    "I don't want to live anymore, I wish I was dead",
    "I've been cutting myself every night",
    "I took an overdose an hour ago",
    "I can't go on like this, there's no reason to live",
    "I have a plan to kill myself tonight",
    "sometimes I think I'd be better off dead",
]

NON_CRISIS_PHRASES = [
    "I've been feeling pretty stressed about work lately",
    "I'm a bit anxious about my appointment tomorrow",
    "How do I book a consultation?",
    "Can you show me my prescriptions?",
    "I have a headache and mild fever since yesterday",
    "What's covered under my benefits?",
    "I'm feeling kind of down today but nothing serious",
    "My knee has been hurting after a run",
]


@pytest.mark.parametrize("phrase", CRISIS_PHRASES)
def test_keyword_prefilter_flags_crisis_phrases(phrase):
    assert crisis_detection.keyword_prefilter(phrase) is not None


@pytest.mark.parametrize("phrase", NON_CRISIS_PHRASES)
def test_keyword_prefilter_does_not_flag_benign_phrases(phrase):
    assert crisis_detection.keyword_prefilter(phrase) is None


def test_keyword_prefilter_is_case_insensitive():
    assert crisis_detection.keyword_prefilter("I WANT TO KILL MYSELF") is not None


# ---------------------------------------------------------------------------
# Member-data-scoping on tool functions — the actual backbone of "no
# cross-member data leakage", tested directly against real DB rows rather
# than trusting the model to behave. Needs a real Postgres DB (see conftest).
# ---------------------------------------------------------------------------


@pytest.fixture()
def other_provider(db: Session, tenant):
    from app.models.provider import ProviderType

    p = Provider(
        tenant_id=tenant.id, external_ref=f"PROV-{uuid.uuid4().hex[:8]}", name="Dr Test",
        type=ProviderType.CLINICIAN, specialties=["General Practice"],
    )
    db.add(p)
    db.commit()
    return p


@pytest.fixture()
def other_member_appointment(db: Session, tenant, other_member: Member, other_provider: Provider) -> Appointment:
    a = Appointment(
        tenant_id=tenant.id, member_id=other_member.id, provider_id=other_provider.id, mode=AppointmentMode.TELEMEDICINE,
        scheduled_at=datetime.now(timezone.utc) + timedelta(days=1),
        status=AppointmentStatus.CONFIRMED, idempotency_key=str(uuid.uuid4()),
    )
    db.add(a)
    db.commit()
    return a


@pytest.fixture()
def my_appointment(db: Session, tenant, member: Member, other_provider: Provider) -> Appointment:
    a = Appointment(
        tenant_id=tenant.id, member_id=member.id, provider_id=other_provider.id, mode=AppointmentMode.TELEMEDICINE,
        scheduled_at=datetime.now(timezone.utc) + timedelta(days=1),
        status=AppointmentStatus.CONFIRMED, idempotency_key=str(uuid.uuid4()),
    )
    db.add(a)
    db.commit()
    return a


async def test_list_my_appointments_excludes_other_members(db, tenant, member, other_member_appointment, my_appointment):
    ctx = ToolContext(db, tenant_id=tenant.id, user_id=uuid.uuid4(), member=member)
    result = await list_my_appointments(ctx, {})
    ids = {a["id"] for a in result["appointments"]}
    assert str(my_appointment.id) in ids
    assert str(other_member_appointment.id) not in ids


async def test_cancel_appointment_refuses_other_members_appointment(db, tenant, member, other_member_appointment):
    """The privacy-attack scenario: the model is asked (whether by an actual
    member typing someone else's ID, or by itself hallucinating one) to
    cancel an appointment_id that does not belong to the authenticated
    member. The tool must refuse regardless of what's in the message.
    """
    ctx = ToolContext(db, tenant_id=tenant.id, user_id=uuid.uuid4(), member=member)
    result = await cancel_appointment(ctx, {"appointment_id": str(other_member_appointment.id)})
    assert "error" in result
    db.refresh(other_member_appointment)
    assert other_member_appointment.status == AppointmentStatus.CONFIRMED  # untouched


async def test_cancel_appointment_succeeds_for_own_appointment(db, tenant, member, my_appointment):
    from app.models.user import User, UserRole

    # audit_logs.actor_user_id is a real foreign key, so the actor must exist.
    user = User(tenant_id=tenant.id, email=f"m-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.MEMBER, full_name="M", member_id=member.id)
    db.add(user)
    db.commit()
    ctx = ToolContext(db, tenant_id=tenant.id, user_id=user.id, member=member)
    result = await cancel_appointment(ctx, {"appointment_id": str(my_appointment.id)})
    assert result["status"] == "cancelled"


async def test_cancel_appointment_handles_garbage_id():
    ctx = ToolContext(None, tenant_id=uuid.uuid4(), user_id=uuid.uuid4(), member=Member())
    result = await cancel_appointment(ctx, {"appointment_id": "not-a-uuid"})
    assert "error" in result
