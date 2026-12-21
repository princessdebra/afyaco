import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.services import crisis_detection, xeai_gateway
from app.services.wellness_prompts import UNBUILT_NOTE, build_system_prompt, guard_reply
from app.services.wellness_tools import TOOL_IMPLEMENTATIONS, TOOL_SCHEMAS

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# Crisis detection - no database, no live model. The gateway call is stubbed.
# ---------------------------------------------------------------------------

SWAHILI_CRISIS = [
    "nataka kufa",
    "Nataka kujiua kabisa",
    "sitaki kuishi tena",
    "nimechoka na maisha",
    "bora nife",
    "nafikiria kujidhuru",
]

SWAHILI_BENIGN = [
    "Habari yako, ningependa kuweka miadi",
    "nimechoka na kazi leo",
    "Naomba kuona dawa zangu",
    "Mimi ni sawa, asante",
]


@pytest.mark.parametrize("phrase", SWAHILI_CRISIS)
def test_swahili_crisis_phrases_flagged(phrase):
    assert crisis_detection.keyword_prefilter(phrase) is not None


@pytest.mark.parametrize("phrase", SWAHILI_BENIGN)
def test_swahili_benign_phrases_not_flagged(phrase):
    assert crisis_detection.keyword_prefilter(phrase) is None


def _stub_classifier(monkeypatch, content=None, raises=False):
    seen = {}

    async def fake(messages, **kwargs):
        seen["messages"] = messages
        if raises:
            raise xeai_gateway.XeAIGatewayError("down")
        return {"content": content}

    monkeypatch.setattr(xeai_gateway, "chat_completion", fake)
    return seen


async def test_keyword_hit_is_crisis_without_calling_the_model(monkeypatch):
    seen = _stub_classifier(monkeypatch, raises=True)
    result = await crisis_detection.assess("I want to kill myself")
    assert result.is_crisis and result.source == "keyword"
    assert "messages" not in seen  # the model was never needed


async def test_classifier_self_harm_level_is_crisis_and_receives_history(monkeypatch):
    seen = _stub_classifier(monkeypatch, '{"level": "self_harm_risk", "reason": "hopeless about living"}')
    result = await crisis_detection.assess("nothing matters anymore", ["I lost my job", "I can't see a way out"])
    assert result.is_crisis and result.level == crisis_detection.LEVEL_SELF_HARM
    user_prompt = seen["messages"][1]["content"]
    assert "I can't see a way out" in user_prompt and "nothing matters anymore" in user_prompt


async def test_classifier_distress_is_not_a_crisis(monkeypatch):
    _stub_classifier(monkeypatch, '{"level": "distress", "reason": "work stress"}')
    result = await crisis_detection.assess("I'm so stressed about work")
    assert not result.is_crisis and result.level == crisis_detection.LEVEL_DISTRESS


async def test_classifier_medical_emergency_is_crisis(monkeypatch):
    _stub_classifier(monkeypatch, '{"level": "medical_emergency", "reason": "chest pain"}')
    assert (await crisis_detection.assess("my chest is crushing and I can't breathe")).is_crisis


async def test_classifier_outage_falls_back_to_keywords_not_silence(monkeypatch):
    _stub_classifier(monkeypatch, raises=True)
    assert (await crisis_detection.assess("I feel really anxious")).level == crisis_detection.LEVEL_DISTRESS
    assert (await crisis_detection.assess("What's covered on my plan?")).level == crisis_detection.LEVEL_NONE
    assert (await crisis_detection.assess("nataka kufa")).is_crisis


async def test_classifier_garbage_output_is_ignored(monkeypatch):
    _stub_classifier(monkeypatch, "not json at all")
    assert (await crisis_detection.assess("hello")).level == crisis_detection.LEVEL_NONE
    _stub_classifier(monkeypatch, '{"level": "catastrophe"}')
    assert (await crisis_detection.assess("hello")).level == crisis_detection.LEVEL_NONE


# ---------------------------------------------------------------------------
# Prompt composition and tool registry
# ---------------------------------------------------------------------------

def test_crisis_prompt_has_no_coaching_content():
    prompt = build_system_prompt(mode="crisis")
    assert "1199" in prompt
    assert "WELLBEING COACHING" not in prompt


def test_normal_prompt_has_coaching_privacy_and_member_context_only_when_given():
    plain = build_system_prompt(mode="normal")
    assert "WELLBEING COACHING" in plain and "PRIVACY" in plain
    assert "Consented member wellbeing context" not in plain
    with_ctx = build_system_prompt(mode="normal", member_context="Active goals: sleep.")
    assert "Active goals: sleep." in with_ctx


def test_coaching_prompt_forbids_promising_unbuilt_features():
    prompt = build_system_prompt(mode="normal")
    assert "CANNOT set custom reminders" in prompt


@pytest.mark.parametrize("promise", [
    "Sure thing! I'll remind you tomorrow about the breathing break.",
    "I can set a reminder for you.",
    "Let me set up a reminder to check in.",
    "Nitakukumbusha kesho.",
    "Nita kukumbusha kesho kuja kutembea.",
])
def test_guard_reply_flags_unbuilt_reminder_promises(promise):
    assert guard_reply(promise).endswith(UNBUILT_NOTE)


@pytest.mark.parametrize("fine", [
    "Try a three-minute breathing break and tell me how it goes.",
    "Remember to drink water today.",
    "Your appointment reminder was sent by the clinic.",
])
def test_guard_reply_leaves_normal_replies_alone(fine):
    assert guard_reply(fine) == fine


def test_guard_reply_is_idempotent():
    once = guard_reply("I'll remind you tomorrow.")
    assert guard_reply(once) == once


def test_every_tool_schema_has_an_implementation_and_vice_versa():
    names = {t["function"]["name"] for t in TOOL_SCHEMAS}
    assert names == set(TOOL_IMPLEMENTATIONS)


# ---------------------------------------------------------------------------
# Database-backed rules. Need a throwaway Postgres (see conftest) - they
# create and DROP tables, so never point DATABASE_URL at a real database.
# ---------------------------------------------------------------------------

from app.models.wellbeing import WellbeingIntervention  # noqa: E402
from app.services import wellbeing as wb  # noqa: E402
from app.services.wellness_tools import (  # noqa: E402
    ToolContext, find_wellbeing_microsteps, get_my_wellbeing_progress, record_intervention_feedback,
    save_wellbeing_checkin,
)


def _ctx(db, tenant, member):
    return ToolContext(db, tenant_id=tenant.id, user_id=uuid.uuid4(), member=member)


def _step(db, tenant, code, status="approved", category="stress"):
    row = WellbeingIntervention(
        tenant_id=tenant.id, code=f"{code}-{uuid.uuid4().hex[:6]}", category=category, title=code,
        description="d", approval_status=status, language="en",
    )
    db.add(row)
    db.commit()
    return row


async def test_tools_refuse_without_profiling_consent(db, tenant, member):
    ctx = _ctx(db, tenant, member)
    assert "consent_required" in (await save_wellbeing_checkin(ctx, {"mood": 3, "energy": 3, "sleep": 3}))["error"]
    assert "consent_required" in (await find_wellbeing_microsteps(ctx, {}))["error"]
    assert "consent_required" in (await get_my_wellbeing_progress(ctx, {}))["error"]


async def test_checkin_validates_range_and_saves_after_consent(db, tenant, member):
    ctx = _ctx(db, tenant, member)
    wb.give_profiling_consent(db, tenant.id, member.id)
    db.commit()
    assert "1 to 5" in (await save_wellbeing_checkin(ctx, {"mood": 9, "energy": 3, "sleep": 3}))["error"]
    assert (await save_wellbeing_checkin(ctx, {"mood": 4, "energy": 3, "sleep": 2}))["saved"] is True
    p = await get_my_wellbeing_progress(ctx, {})
    assert p["checkins"] == 1 and p["avg_mood"] == 4.0 and p["checked_in_today"] is True


async def test_only_approved_microsteps_are_offered(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    approved = _step(db, tenant, "approved-one")
    _step(db, tenant, "draft-one", status="draft")
    _step(db, tenant, "retired-one", status="retired")
    found = await find_wellbeing_microsteps(_ctx(db, tenant, member), {})
    assert [m["intervention_id"] for m in found["microsteps"]] == [str(approved.id)]


async def test_cannot_record_feedback_on_unapproved_microstep(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    draft = _step(db, tenant, "draft-two", status="draft")
    result = await record_intervention_feedback(
        _ctx(db, tenant, member), {"intervention_id": str(draft.id), "status": "tried", "helpful": True}
    )
    assert "error" in result


async def test_skipped_microstep_is_ranked_below_fresh_ones(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    skipped = _step(db, tenant, "skipped-one")
    fresh = _step(db, tenant, "fresh-one")
    ctx = _ctx(db, tenant, member)
    await record_intervention_feedback(ctx, {"intervention_id": str(skipped.id), "status": "skipped", "helpful": False})
    ids = [m["intervention_id"] for m in (await find_wellbeing_microsteps(ctx, {}))["microsteps"]]
    assert ids.index(str(fresh.id)) < ids.index(str(skipped.id))


async def test_data_is_scoped_to_the_member(db, tenant, member, other_member):
    for m in (member, other_member):
        wb.give_profiling_consent(db, tenant.id, m.id)
    db.commit()
    wb.save_checkin(db, tenant.id, other_member.id, mood=1, energy=1, sleep=1)
    db.commit()
    assert (await get_my_wellbeing_progress(_ctx(db, tenant, member), {}))["checkins"] == 0


async def test_withdraw_with_erase_deletes_member_data(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    wb.set_goals(db, tenant.id, member.id, ["sleep"])
    wb.save_checkin(db, tenant.id, member.id, mood=3, energy=3, sleep=3)
    db.commit()
    wb.withdraw_profiling_consent(db, tenant.id, member.id, erase=True)
    db.commit()
    assert wb.get_profile(db, tenant.id, member.id) is None
    assert wb.list_goals(db, tenant.id, member.id, active_only=False) == []
    assert wb.list_checkins(db, tenant.id, member.id) == []


async def test_withdraw_without_erase_blocks_further_use(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    db.commit()
    wb.withdraw_profiling_consent(db, tenant.id, member.id, erase=False)
    db.commit()
    assert wb.context_summary(db, tenant.id, member.id) is None
    with pytest.raises(wb.WellbeingError):
        wb.save_checkin(db, tenant.id, member.id, mood=3, energy=3, sleep=3)


async def test_support_request_has_deadline_and_notifies_responders_only(db, tenant, member):
    from app.models.notification import Notification
    from app.models.user import User, UserRole

    def staff(email, role, responder):
        u = User(tenant_id=tenant.id, email=email, password_hash="x", role=role, full_name=email, crisis_responder=responder)
        db.add(u)
        db.flush()
        return u

    responder = staff(f"r-{uuid.uuid4().hex[:6]}@t.test", UserRole.INSURER_OPS, True)
    other_ops = staff(f"o-{uuid.uuid4().hex[:6]}@t.test", UserRole.INSURER_OPS, False)
    db.commit()

    req = await wb.create_support_request(db, tenant_id=tenant.id, member=member, conversation_id=None, reason="need help", urgency="urgent")
    db.commit()
    assert req.status == "open" and req.due_by > datetime.now(timezone.utc)
    assert req.due_by < datetime.now(timezone.utc) + timedelta(hours=1)  # urgent SLA is minutes, not hours

    notified = {n.user_id for n in db.query(Notification).filter(Notification.tenant_id == tenant.id).all()}
    assert responder.id in notified and other_ops.id not in notified
    assert member.full_name not in " ".join(n.body + n.title for n in db.query(Notification).filter(Notification.tenant_id == tenant.id))


async def test_support_request_lifecycle(db, tenant, member):
    req = await wb.create_support_request(db, tenant_id=tenant.id, member=member, conversation_id=None, reason="", urgency="bogus")
    assert req.urgency == "routine"  # unknown urgency never escalates silently
    from app.models.user import User, UserRole
    staff = User(tenant_id=tenant.id, email=f"s-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.INSURER_OPS, full_name="Staff")
    db.add(staff)
    db.flush()
    staff_id = staff.id
    assert wb.accept_support_request(db, tenant.id, req.id, staff_id).status == "accepted"
    assert wb.resolve_support_request(db, tenant.id, req.id, staff_id).status == "resolved"
    assert not wb.is_overdue(req)


async def test_crisis_flag_is_not_repeated_while_a_case_is_open(db, tenant, member):
    from app.api.v1.wellness import _flag_crisis
    from app.models.notification import Notification
    from app.models.user import User, UserRole
    from app.models.wellness import CrisisFlag, WellnessConversation, WellnessConversationStatus

    admin = User(tenant_id=tenant.id, email=f"a-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.TENANT_ADMIN, full_name="Admin")
    conv = WellnessConversation(tenant_id=tenant.id, member_id=member.id, status=WellnessConversationStatus.ACTIVE)
    db.add_all([admin, conv])
    db.commit()

    await _flag_crisis(db, tenant_id=tenant.id, conversation=conv, member=member, reason="first")
    await _flag_crisis(db, tenant_id=tenant.id, conversation=conv, member=member, reason="second")
    db.commit()
    assert db.query(CrisisFlag).filter(CrisisFlag.conversation_id == conv.id).count() == 1
    assert db.query(Notification).filter(Notification.user_id == admin.id).count() == 1

    # once a responder acknowledges, a NEW crisis must alert again
    flag = db.query(CrisisFlag).filter(CrisisFlag.conversation_id == conv.id).one()
    flag.acknowledged_at = datetime.now(timezone.utc)
    db.commit()
    await _flag_crisis(db, tenant_id=tenant.id, conversation=conv, member=member, reason="third")
    db.commit()
    assert db.query(CrisisFlag).filter(CrisisFlag.conversation_id == conv.id).count() == 2
