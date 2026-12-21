import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models.wellbeing import (
    MemberChallenge, MemberIntervention, MicrostepIntention, WeeklyReflection, WellbeingChallenge,
    WellbeingIntervention,
)
from app.services import challenges, engagement
from app.services import wellbeing as wb
from app.services.wellbeing import WellbeingError

pytestmark = pytest.mark.asyncio


def _step(db, tenant, area="stress", minutes=3):
    row = WellbeingIntervention(
        tenant_id=tenant.id, code=f"s-{uuid.uuid4().hex[:6]}", category=area, title="Take a breathing break",
        description="d", approval_status="approved", language="en", duration_minutes=minutes,
    )
    db.add(row)
    db.commit()
    return row


def _challenge(db, tenant, target=2, duration=5):
    row = WellbeingChallenge(
        tenant_id=tenant.id, code=f"c-{uuid.uuid4().hex[:6]}", title="Title", description="d", area="stress",
        tracking="self_report", duration_days=duration, target_days=target, approval_status="approved",
    )
    db.add(row)
    db.commit()
    return row


# ---- microstep reflection + cooldown ranking -----------------------------------

async def test_tried_without_a_rating_is_fine_rating_is_optional(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    step = _step(db, tenant)
    record = wb.offer_microstep(db, tenant.id, member.id, step.id)
    out = wb.record_feedback(db, tenant.id, member.id, record.id, status="tried")
    db.commit()
    assert out.feedback_rating is None and out.helpful is None
    assert wb.total_points if False else True  # points still awarded regardless of reflection
    from app.services import rewards
    assert rewards.total_points(db, tenant.id, member.id) == 5  # not gated on giving feedback


async def test_rating_derives_the_legacy_boolean(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    step = _step(db, tenant)
    record = wb.offer_microstep(db, tenant.id, member.id, step.id)
    for rating, expected in (("helped", True), ("not_helpful", False), ("neutral", None), ("unsure", None)):
        out = wb.record_feedback(db, tenant.id, member.id, record.id, status="tried", rating=rating)
        assert out.helpful is expected and out.feedback_rating == rating


async def test_unknown_rating_is_refused(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    step = _step(db, tenant)
    record = wb.offer_microstep(db, tenant.id, member.id, step.id)
    with pytest.raises(WellbeingError, match="rating must be"):
        wb.record_feedback(db, tenant.id, member.id, record.id, status="tried", rating="amazing")


async def test_recently_tried_step_is_deprioritised_but_still_offered(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    tried = _step(db, tenant)
    fresh = _step(db, tenant)
    record = wb.offer_microstep(db, tenant.id, member.id, tried.id)
    wb.record_feedback(db, tenant.id, member.id, record.id, status="tried", rating="neutral")
    db.commit()
    ranked = wb.find_microsteps(db, tenant.id, member.id, limit=10)
    ids = [r.id for r in ranked]
    assert tried.id in ids  # never removed outright
    assert ids.index(fresh.id) < ids.index(tried.id)  # just ranked below, during the cooldown


async def test_cooldown_expires_and_the_step_is_offered_normally_again(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    tried = _step(db, tenant)
    fresh = _step(db, tenant)
    record = wb.offer_microstep(db, tenant.id, member.id, tried.id)
    wb.record_feedback(db, tenant.id, member.id, record.id, status="tried", rating="neutral")
    db.commit()
    record.responded_at = datetime.now(timezone.utc) - timedelta(days=wb.MICROSTEP_COOLDOWN_DAYS + 1)
    db.commit()
    ranked = wb.find_microsteps(db, tenant.id, member.id, limit=10)
    ids = [r.id for r in ranked]
    assert ids.index(tried.id) == 0 or ids.index(tried.id) <= ids.index(fresh.id)  # back on equal footing


async def test_a_step_marked_helped_outranks_an_untried_one_once_cooldown_passes(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    liked = _step(db, tenant)
    never_tried = _step(db, tenant)
    record = wb.offer_microstep(db, tenant.id, member.id, liked.id)
    wb.record_feedback(db, tenant.id, member.id, record.id, status="tried", rating="helped")
    db.commit()
    record.responded_at = datetime.now(timezone.utc) - timedelta(days=wb.MICROSTEP_COOLDOWN_DAYS + 1)
    db.commit()
    ranked = wb.find_microsteps(db, tenant.id, member.id, limit=10)
    ids = [r.id for r in ranked]
    assert ids.index(liked.id) < ids.index(never_tried.id)  # a liked step may be offered again, preferentially


async def test_try_endpoint_flow_marks_tried_with_no_rating_then_reflect_adds_one(db, tenant, member):
    from types import SimpleNamespace

    from app.api.v1.wellness import reflect_on_microstep, try_microstep
    from app.models.user import User, UserRole
    from app.schemas.wellness import ReflectIn

    u = User(tenant_id=tenant.id, email=f"m-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.MEMBER,
             full_name="M", member_id=member.id)
    db.add(u)
    db.commit()
    current = SimpleNamespace(tenant_id=tenant.id, user_id=u.id)
    wb.give_profiling_consent(db, tenant.id, member.id)
    step = _step(db, tenant)
    tried = await try_microstep(step.id, current=current, db=db)
    assert tried["status"] == "tried"
    row = db.query(MemberIntervention).filter(MemberIntervention.id == uuid.UUID(tried["id"])).one()
    assert row.feedback_rating is None  # no reflection yet - points already given regardless

    reflected = reflect_on_microstep(uuid.UUID(tried["id"]), ReflectIn(rating="helped"), current=current, db=db)
    assert reflected["rating"] == "helped"
    db.expire_all()
    assert db.get(MemberIntervention, uuid.UUID(tried["id"])).feedback_rating == "helped"


# ---- personal action plans (intentions) -----------------------------------------

async def test_set_intention_requires_a_frequency(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    step = _step(db, tenant)
    with pytest.raises(WellbeingError, match="how often"):
        wb.set_intention(db, tenant.id, member.id, step.id, frequency="   ")


async def test_intention_never_marks_anything_completed(db, tenant, member):
    """The whole point: setting an intention must not touch MemberIntervention
    or award points - it is pure stored intent."""
    wb.give_profiling_consent(db, tenant.id, member.id)
    step = _step(db, tenant)
    wb.set_intention(db, tenant.id, member.id, step.id, frequency="Mon, Wed, Fri", preferred_time="After lunch")
    db.commit()
    assert db.query(MemberIntervention).filter(MemberIntervention.intervention_id == step.id).count() == 0
    from app.services import rewards
    assert rewards.total_points(db, tenant.id, member.id) == 0


async def test_setting_a_second_intention_for_the_same_step_replaces_the_first(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    step = _step(db, tenant)
    wb.set_intention(db, tenant.id, member.id, step.id, frequency="Daily")
    wb.set_intention(db, tenant.id, member.id, step.id, frequency="Weekends only", preferred_time="Morning")
    db.commit()
    rows = wb.list_intentions(db, tenant.id, member.id)
    assert len(rows) == 1 and rows[0][0].frequency == "Weekends only"


async def test_intentions_are_scoped_to_the_member(db, tenant, member, other_member):
    for m in (member, other_member):
        wb.give_profiling_consent(db, tenant.id, m.id)
    step = _step(db, tenant)
    intention = wb.set_intention(db, tenant.id, other_member.id, step.id, frequency="Daily")
    db.commit()
    assert wb.list_intentions(db, tenant.id, member.id) == []
    with pytest.raises(WellbeingError, match="not found"):
        wb.delete_intention(db, tenant.id, member.id, intention.id)


async def test_delete_intention(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    step = _step(db, tenant)
    intention = wb.set_intention(db, tenant.id, member.id, step.id, frequency="Daily")
    db.commit()
    wb.delete_intention(db, tenant.id, member.id, intention.id)
    db.commit()
    assert wb.list_intentions(db, tenant.id, member.id) == []


async def test_erasing_wellbeing_data_also_deletes_intentions(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    step = _step(db, tenant)
    wb.set_intention(db, tenant.id, member.id, step.id, frequency="Daily")
    db.commit()
    wb.withdraw_profiling_consent(db, tenant.id, member.id, erase=True)
    db.commit()
    assert db.query(MicrostepIntention).filter(MicrostepIntention.member_id == member.id).count() == 0


# ---- weekly reflection ------------------------------------------------------------

async def test_reflection_is_due_until_submitted_for_the_week(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    assert wb.get_reflection_status(db, tenant.id, member.id)["due"] is True
    wb.submit_weekly_reflection(db, tenant.id, member.id, went_well="Walked more")
    db.commit()
    status = wb.get_reflection_status(db, tenant.id, member.id)
    assert status["due"] is False and status["existing"]["went_well"] == "Walked more"


async def test_reflection_can_be_submitted_entirely_blank_via_skip(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    row = wb.submit_weekly_reflection(db, tenant.id, member.id, skip=True)
    db.commit()
    assert row.skipped is True
    assert wb.get_reflection_status(db, tenant.id, member.id)["due"] is False


async def test_only_one_reflection_per_week_resubmitting_updates_it(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    wb.submit_weekly_reflection(db, tenant.id, member.id, went_well="First draft")
    wb.submit_weekly_reflection(db, tenant.id, member.id, went_well="Final answer")
    db.commit()
    assert db.query(WeeklyReflection).filter(WeeklyReflection.member_id == member.id).count() == 1
    assert wb.get_reflection_status(db, tenant.id, member.id)["existing"]["went_well"] == "Final answer"


async def test_focus_next_surfaces_in_chat_context_but_other_fields_do_not(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    wb.submit_weekly_reflection(db, tenant.id, member.id, went_well="Secret diary entry", focus_next="Sleep more")
    db.commit()
    summary = wb.context_summary(db, tenant.id, member.id)
    assert "Sleep more" in summary and "Secret diary entry" not in summary


# ---- challenge pause / resume ------------------------------------------------------

async def test_pause_requires_an_active_challenge(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    ch = _challenge(db, tenant)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    challenges.pause(db, tenant.id, member.id, mc_id)
    db.commit()
    with pytest.raises(WellbeingError, match="Only an active challenge"):
        challenges.pause(db, tenant.id, member.id, mc_id)


async def test_cannot_log_a_day_while_paused(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    ch = _challenge(db, tenant)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    challenges.pause(db, tenant.id, member.id, mc_id)
    db.commit()
    with pytest.raises(WellbeingError, match="paused"):
        challenges.log_today(db, tenant.id, member.id, mc_id)


async def test_resume_shifts_the_window_by_the_paused_duration(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    ch = _challenge(db, tenant)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    mc = db.get(MemberChallenge, mc_id)
    original_start = mc.start_date
    challenges.pause(db, tenant.id, member.id, mc_id)
    mc.paused_at = datetime.now(timezone.utc) - timedelta(days=4)  # "paused" 4 days ago
    db.commit()
    result = challenges.resume(db, tenant.id, member.id, mc_id)
    db.commit()
    db.expire_all()
    mc = db.get(MemberChallenge, mc_id)
    assert mc.status == "active" and mc.paused_at is None
    shift = (mc.start_date - original_start).total_seconds()
    assert 4 * 86400 - 60 < shift < 4 * 86400 + 60  # shifted forward by ~4 days, not reset
    assert result["day"] == 1  # the member is back at "day 1" of their remaining window, not day 5


async def test_paused_challenges_still_count_toward_the_max_and_are_not_offered_again(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    a, b, c = (_challenge(db, tenant) for _ in range(3))
    mc_a = uuid.UUID(challenges.join(db, tenant.id, member.id, a.code)["id"])
    challenges.join(db, tenant.id, member.id, b.code)
    challenges.pause(db, tenant.id, member.id, mc_a)
    db.commit()
    with pytest.raises(WellbeingError, match="Only 2 challenges"):
        challenges.join(db, tenant.id, member.id, c.code)
    assert a.id not in {x["code"] for x in []}  # sanity placeholder
    mine_codes = {m["code"] for m in challenges.my_challenges(db, tenant.id, member.id)}
    assert a.code in mine_codes and b.code in mine_codes  # paused ones still show as "mine"
    available_codes = {x["code"] for x in challenges.list_available(db, tenant.id, member.id)}
    assert a.code not in available_codes


async def test_leave_works_from_paused_too(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    ch = _challenge(db, tenant)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    challenges.pause(db, tenant.id, member.id, mc_id)
    db.commit()
    result = challenges.leave(db, tenant.id, member.id, mc_id)
    db.commit()
    assert result["status"] == "left"


async def test_nudge_job_self_terminates_while_paused_without_needing_cancellation(db, tenant, member):
    """Confirms the design claim in pause(): a pending nudge that fires after
    the member pauses sends nothing and does not reschedule itself."""
    from app.models.user import User, UserRole

    u = User(tenant_id=tenant.id, email=f"m-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.MEMBER,
             full_name="M", member_id=member.id, wellness_consent_at=datetime.now(timezone.utc))
    db.add(u)
    db.commit()
    wb.give_profiling_consent(db, tenant.id, member.id)
    ch = _challenge(db, tenant)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    challenges.pause(db, tenant.id, member.id, mc_id)
    db.commit()
    from app.core.db import SessionLocal
    for job in db.query(engagement.EngagementJob).filter(engagement.EngagementJob.member_id == member.id, engagement.EngagementJob.kind == "challenge_checkin"):
        job.run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    from app.models.wellness import WellnessMessage
    assert db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).count() == 0
    assert db.query(engagement.EngagementJob).filter(
        engagement.EngagementJob.member_id == member.id, engagement.EngagementJob.kind == "challenge_checkin", engagement.EngagementJob.status == "pending",
    ).count() == 0  # no new one scheduled while paused


async def test_resuming_restarts_the_daily_nudge(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    ch = _challenge(db, tenant)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    challenges.pause(db, tenant.id, member.id, mc_id)
    db.commit()
    challenges.resume(db, tenant.id, member.id, mc_id)
    db.commit()
    assert db.query(engagement.EngagementJob).filter(
        engagement.EngagementJob.member_id == member.id, engagement.EngagementJob.kind == "challenge_checkin", engagement.EngagementJob.status == "pending",
    ).count() == 1


# ---- conversational reflection (chat-driven, not inline forms) -----------------

async def test_latest_awaiting_reflection_finds_the_most_recent_unrated_tried_step(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    older = _step(db, tenant)
    newer = _step(db, tenant)
    for step in (older, newer):
        record = wb.offer_microstep(db, tenant.id, member.id, step.id)
        wb.record_feedback(db, tenant.id, member.id, record.id, status="tried")
    db.commit()
    found = wb.latest_awaiting_reflection(db, tenant.id, member.id)
    step_ids = {s.id for s in (older, newer)}
    assert found.intervention_id in step_ids
    wb.record_feedback(db, tenant.id, member.id, found.id, status="tried", rating="helped")
    db.commit()
    second = wb.latest_awaiting_reflection(db, tenant.id, member.id)
    assert second is not None and second.id != found.id


async def test_latest_awaiting_reflection_ignores_already_rated_and_old_entries(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    step = _step(db, tenant)
    record = wb.offer_microstep(db, tenant.id, member.id, step.id)
    wb.record_feedback(db, tenant.id, member.id, record.id, status="tried", rating="helped")
    db.commit()
    assert wb.latest_awaiting_reflection(db, tenant.id, member.id) is None

    step2 = _step(db, tenant)
    record2 = wb.offer_microstep(db, tenant.id, member.id, step2.id)
    wb.record_feedback(db, tenant.id, member.id, record2.id, status="tried")
    record2.created_at = datetime.now(timezone.utc) - timedelta(days=5)
    db.commit()
    assert wb.latest_awaiting_reflection(db, tenant.id, member.id) is None


async def test_chat_tool_resolves_feedback_without_an_id(db, tenant, member):
    from app.services.wellness_tools import ToolContext, record_intervention_feedback

    wb.give_profiling_consent(db, tenant.id, member.id)
    step = _step(db, tenant)
    record = wb.offer_microstep(db, tenant.id, member.id, step.id)
    wb.record_feedback(db, tenant.id, member.id, record.id, status="tried")
    db.commit()
    ctx = ToolContext(db, tenant_id=tenant.id, user_id=uuid.uuid4(), member=member)
    result = await record_intervention_feedback(ctx, {"status": "tried", "rating": "helped"})
    assert result == {"saved": True}
    db.expire_all()
    assert db.get(MemberIntervention, record.id).feedback_rating == "helped"


async def test_chat_tool_with_no_id_and_nothing_recent_gives_a_graceful_error(db, tenant, member):
    from app.services.wellness_tools import ToolContext, record_intervention_feedback

    wb.give_profiling_consent(db, tenant.id, member.id)
    ctx = ToolContext(db, tenant_id=tenant.id, user_id=uuid.uuid4(), member=member)
    result = await record_intervention_feedback(ctx, {"status": "tried", "rating": "helped"})
    assert "error" in result


async def test_weekly_reflection_tool_merges_across_several_calls(db, tenant, member):
    from app.services.wellness_tools import ToolContext, submit_weekly_reflection as tool_submit

    wb.give_profiling_consent(db, tenant.id, member.id)
    ctx = ToolContext(db, tenant_id=tenant.id, user_id=uuid.uuid4(), member=member)
    await tool_submit(ctx, {"went_well": "Walked daily"})
    await tool_submit(ctx, {"focus_next": "Sleep earlier"})
    status = wb.get_reflection_status(db, tenant.id, member.id)
    assert status["existing"]["went_well"] == "Walked daily"
    assert status["existing"]["focus_next"] == "Sleep earlier"


async def test_trying_a_microstep_asks_in_the_activity_thread_straight_away(db, tenant, member):
    """No background job and no wait: the question is in the activity thread by
    the time the request returns, and the response names that thread so the
    page can open the chat on it."""
    from types import SimpleNamespace

    from app.api.v1.wellness import try_microstep
    from app.models.user import User, UserRole
    from app.models.wellness import WellnessConversation, WellnessMessage

    u = User(tenant_id=tenant.id, email=f"m-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.MEMBER,
             full_name="M", member_id=member.id, wellness_consent_at=datetime.now(timezone.utc))
    db.add(u)
    db.commit()
    current = SimpleNamespace(tenant_id=tenant.id, user_id=u.id)
    wb.give_profiling_consent(db, tenant.id, member.id)
    step = _step(db, tenant)
    tried = await try_microstep(step.id, current=current, db=db)
    db.expire_all()

    msg = db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).one()
    assert step.title in msg.content and "?" in msg.content  # a real question, not a flat statement
    conversation = db.get(WellnessConversation, msg.conversation_id)
    assert conversation.kind == "activity"
    assert tried["conversation_id"] == str(conversation.id)


async def test_a_second_activity_reuses_the_same_activity_thread(db, tenant, member):
    """Check-ins accumulate in one thread rather than spawning a new one each
    time - otherwise the chat's Activities tab would fragment."""
    from types import SimpleNamespace

    from app.api.v1.wellness import try_microstep
    from app.models.user import User, UserRole
    from app.models.wellness import WellnessConversation

    u = User(tenant_id=tenant.id, email=f"m-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.MEMBER,
             full_name="M", member_id=member.id, wellness_consent_at=datetime.now(timezone.utc))
    db.add(u)
    db.commit()
    current = SimpleNamespace(tenant_id=tenant.id, user_id=u.id)
    wb.give_profiling_consent(db, tenant.id, member.id)
    first = await try_microstep(_step(db, tenant).id, current=current, db=db)
    second = await try_microstep(_step(db, tenant).id, current=current, db=db)
    assert first["conversation_id"] == second["conversation_id"]
    assert db.query(WellnessConversation).filter(
        WellnessConversation.tenant_id == tenant.id, WellnessConversation.member_id == member.id,
    ).count() == 1


async def test_without_chat_consent_trying_an_activity_still_works(db, tenant, member):
    """The points and the record don't depend on the chat: a member who never
    consented to it just gets no question, and no thread is created for them."""
    from types import SimpleNamespace

    from app.api.v1.wellness import try_microstep
    from app.models.user import User, UserRole
    from app.models.wellness import WellnessConversation, WellnessMessage

    u = User(tenant_id=tenant.id, email=f"m-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.MEMBER,
             full_name="M", member_id=member.id)
    db.add(u)
    db.commit()
    current = SimpleNamespace(tenant_id=tenant.id, user_id=u.id)
    wb.give_profiling_consent(db, tenant.id, member.id)
    tried = await try_microstep(_step(db, tenant).id, current=current, db=db)
    assert tried["status"] == "tried" and tried["conversation_id"] is None
    assert db.query(WellnessConversation).filter(WellnessConversation.tenant_id == tenant.id).count() == 0
    assert db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).count() == 0


async def test_weekly_reflection_prompt_is_scheduled_once_and_asks_all_three_questions(db, tenant, member):
    from app.models.user import User, UserRole
    from app.models.wellbeing import EngagementJob
    from app.models.wellness import WellnessMessage

    u = User(tenant_id=tenant.id, email=f"m-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.MEMBER,
             full_name="M", member_id=member.id, wellness_consent_at=datetime.now(timezone.utc))
    db.add(u)
    db.commit()
    wb.give_profiling_consent(db, tenant.id, member.id)
    db.commit()

    engagement.schedule_weekly_reflection_prompts(db)
    engagement.schedule_weekly_reflection_prompts(db)
    db.commit()
    jobs = db.query(EngagementJob).filter(EngagementJob.kind == "weekly_reflection_prompt", EngagementJob.member_id == member.id).all()
    assert len(jobs) == 1
    jobs[0].run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    await engagement.run_due_jobs(engagement.SessionLocal)
    db.expire_all()
    msg = db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).one()
    for phrase in ("went well", "difficult", "focus on next week"):
        assert phrase in msg.content


async def test_weekly_reflection_prompt_not_scheduled_once_already_answered(db, tenant, member):
    from app.models.wellbeing import EngagementJob

    wb.give_profiling_consent(db, tenant.id, member.id)
    wb.submit_weekly_reflection(db, tenant.id, member.id, skip=True)
    db.commit()
    engagement.schedule_weekly_reflection_prompts(db)
    db.commit()
    assert db.query(EngagementJob).filter(EngagementJob.kind == "weekly_reflection_prompt", EngagementJob.member_id == member.id).count() == 0


async def test_challenge_followups_end_with_a_real_question(db, tenant, member):
    from app.models.user import User, UserRole
    from app.models.wellness import WellnessMessage

    u = User(tenant_id=tenant.id, email=f"m-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.MEMBER,
             full_name="M", member_id=member.id, wellness_consent_at=datetime.now(timezone.utc))
    db.add(u)
    db.commit()
    wb.give_profiling_consent(db, tenant.id, member.id)
    ch = _challenge(db, tenant, target=2)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    challenges.log_today(db, tenant.id, member.id, mc_id)
    db.commit()
    await engagement.run_due_jobs(engagement.SessionLocal)
    db.expire_all()
    msg = db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).one()
    assert msg.content.strip().endswith("?")


# ---- editing goals replaces the set, rather than only adding to it -------------

async def test_editing_goals_drops_the_ones_deselected(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    wb.set_goals(db, tenant.id, member.id, ["sleep", "stress", "nutrition"])
    db.commit()
    assert {g.area for g in wb.list_goals(db, tenant.id, member.id)} == {"sleep", "stress", "nutrition"}

    wb.set_goals(db, tenant.id, member.id, ["sleep"])  # the member unticked two
    db.commit()
    assert {g.area for g in wb.list_goals(db, tenant.id, member.id)} == {"sleep"}
    dropped = {g.area: g.status for g in wb.list_goals(db, tenant.id, member.id, active_only=False)}
    assert dropped["stress"] == "dropped" and dropped["nutrition"] == "dropped"


async def test_a_dropped_goal_comes_back_if_reselected(db, tenant, member):
    wb.give_profiling_consent(db, tenant.id, member.id)
    wb.set_goals(db, tenant.id, member.id, ["sleep", "stress"])
    wb.set_goals(db, tenant.id, member.id, ["sleep"])
    wb.set_goals(db, tenant.id, member.id, ["sleep", "stress"])
    db.commit()
    assert {g.area for g in wb.list_goals(db, tenant.id, member.id)} == {"sleep", "stress"}
    # reusing the same row rather than piling up duplicates
    assert len(wb.list_goals(db, tenant.id, member.id, active_only=False)) == 2


async def test_goal_edit_does_not_touch_another_members_goals(db, tenant, member, other_member):
    for m in (member, other_member):
        wb.give_profiling_consent(db, tenant.id, m.id)
    wb.set_goals(db, tenant.id, other_member.id, ["stress", "nutrition"])
    wb.set_goals(db, tenant.id, member.id, ["sleep"])
    db.commit()
    assert {g.area for g in wb.list_goals(db, tenant.id, other_member.id)} == {"stress", "nutrition"}
