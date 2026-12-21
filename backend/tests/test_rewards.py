import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.db import SessionLocal
from app.models.notification import Notification, NotificationType
from app.models.user import User, UserRole
from app.models.wellbeing import (
    EngagementJob, MemberChallenge, MemberChallengeLog, PointsLedger, WellbeingChallenge, WellbeingIntervention,
)
from app.models.wellness import WellnessMessage
from app.services import challenges, engagement, journeys_api, rewards
from app.services import wellbeing as wb
from app.services.wellness_prompts import REWARD_NOTE, guard_reply
from app.services.wellness_tools import (
    ToolContext, get_my_rewards, join_wellbeing_challenge, list_available_wellbeing_challenges, log_challenge_progress,
)

pytestmark = pytest.mark.asyncio

D = date(2026, 11, 19)


# ---- pure: streaks and the prize-promise guard --------------------------------

def test_streak_empty():
    assert rewards.compute_streaks(set(), D) == (0, 0)


def test_streak_counts_today_and_back():
    days = {D, D - timedelta(days=1), D - timedelta(days=2)}
    assert rewards.compute_streaks(days, D) == (3, 3)


def test_streak_is_not_broken_until_a_whole_day_is_missed():
    days = {D - timedelta(days=1), D - timedelta(days=2)}  # nothing yet today
    assert rewards.compute_streaks(days, D) == (2, 2)


def test_streak_resets_after_a_gap_but_remembers_best():
    days = {D - timedelta(days=k) for k in (0, 1, 5, 6, 7, 8)}
    assert rewards.compute_streaks(days, D) == (2, 4)


def test_streak_broken_when_yesterday_missed():
    assert rewards.compute_streaks({D - timedelta(days=2)}, D)[0] == 0


@pytest.mark.parametrize("promise", [
    "Finish the challenge and you'll earn a discount!",
    "You can redeem your points for airtime.",
    "Keep going to win a prize.",
    "Stay active to get lower premiums.",
])
def test_guard_flags_reward_promises(promise):
    assert guard_reply(promise).endswith(REWARD_NOTE)


@pytest.mark.parametrize("fine", [
    "You've earned 15 points and a 3-day streak - nice effort.",
    "Feel free to tell me how the walk went.",
    "Your claim is with the insurer.",
])
def test_guard_leaves_normal_points_talk_alone(fine):
    assert guard_reply(fine) == fine


# ---- helpers -------------------------------------------------------------------

def _consent(db, tenant, member, reminders=False):
    wb.give_profiling_consent(db, tenant.id, member.id)
    if reminders:
        journeys_api.set_reminders(db, tenant.id, member.id, enabled=True, hour=8)
    db.commit()


def _challenge(db, tenant, code="walk", tracking="self_report", duration=7, target=3, status="approved"):
    c = WellbeingChallenge(
        tenant_id=tenant.id, code=f"{code}-{uuid.uuid4().hex[:6]}", title=f"Title {code}", description="d", area="physical_activity",
        tracking=tracking, duration_days=duration, target_days=target, approval_status=status,
    )
    db.add(c)
    db.commit()
    return c


def _user(db, tenant, member):
    u = User(tenant_id=tenant.id, email=f"u-{uuid.uuid4().hex[:8]}@t.test", password_hash="x", role=UserRole.MEMBER,
             full_name="U", member_id=member.id, wellness_consent_at=datetime.now(timezone.utc))
    db.add(u)
    db.commit()
    return u


def _ctx(db, tenant, member):
    return ToolContext(db, tenant_id=tenant.id, user_id=uuid.uuid4(), member=member)


def _points(db, member):
    db.expire_all()
    return rewards.total_points(db, member.tenant_id, member.id)


# ---- points ---------------------------------------------------------------------

async def test_award_is_idempotent(db, tenant, member):
    assert rewards.award(db, tenant.id, member.id, "checkin", "k1") == 5
    assert rewards.award(db, tenant.id, member.id, "checkin", "k1") == 0
    assert rewards.total_points(db, tenant.id, member.id) == 5


async def test_microstep_points_are_capped_per_day(db, tenant, member):
    got = [rewards.award(db, tenant.id, member.id, "microstep", f"m{i}") for i in range(5)]
    assert got == [5, 5, 5, 0, 0]


async def test_checkin_awards_once_per_day(db, tenant, member):
    _consent(db, tenant, member)
    wb.save_checkin(db, tenant.id, member.id, mood=3, energy=3, sleep=3)
    wb.save_checkin(db, tenant.id, member.id, mood=4, energy=4, sleep=4)
    db.commit()
    assert _points(db, member) == 5


async def test_microstep_points_only_when_tried_not_skipped(db, tenant, member):
    _consent(db, tenant, member)
    step = WellbeingIntervention(tenant_id=tenant.id, code=f"s-{uuid.uuid4().hex[:6]}", category="stress", title="t",
                                 description="d", approval_status="approved", language="en")
    db.add(step)
    db.commit()
    a = wb.offer_microstep(db, tenant.id, member.id, step.id)
    b = wb.offer_microstep(db, tenant.id, member.id, step.id)
    wb.record_feedback(db, tenant.id, member.id, a.id, status="skipped", helpful=False, feedback=None)
    assert rewards.total_points(db, tenant.id, member.id) == 0
    wb.record_feedback(db, tenant.id, member.id, b.id, status="tried", helpful=True, feedback=None)
    assert rewards.total_points(db, tenant.id, member.id) == 5


# ---- challenges -------------------------------------------------------------------

async def test_only_approved_challenges_are_listed_and_joinable(db, tenant, member):
    _consent(db, tenant, member)
    ok = _challenge(db, tenant, "ok")
    draft = _challenge(db, tenant, "draft", status="draft")
    codes = [c["code"] for c in challenges.list_available(db, tenant.id, member.id)]
    assert ok.code in codes and draft.code not in codes
    with pytest.raises(wb.WellbeingError):
        challenges.join(db, tenant.id, member.id, draft.code)


async def test_challenge_requires_consent(db, tenant, member):
    ch = _challenge(db, tenant)
    with pytest.raises(wb.WellbeingError):
        challenges.join(db, tenant.id, member.id, ch.code)
    assert "consent_required" in (await list_available_wellbeing_challenges(_ctx(db, tenant, member), {}))["error"]


async def test_cannot_join_twice_or_more_than_two_at_once(db, tenant, member):
    _consent(db, tenant, member)
    a, b, c = (_challenge(db, tenant, n) for n in "abc")
    challenges.join(db, tenant.id, member.id, a.code)
    with pytest.raises(wb.WellbeingError):
        challenges.join(db, tenant.id, member.id, a.code)
    challenges.join(db, tenant.id, member.id, b.code)
    with pytest.raises(wb.WellbeingError):
        challenges.join(db, tenant.id, member.id, c.code)


async def test_a_day_counts_once_and_gives_points_once(db, tenant, member):
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, target=5)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    first = challenges.log_today(db, tenant.id, member.id, mc_id)
    again = challenges.log_today(db, tenant.id, member.id, mc_id)
    db.commit()
    assert first["points"] == 10 and first["challenge"]["logged_days"] == 1
    assert again["already_logged_today"] is True and again["points"] == 0
    assert _points(db, member) == 10


async def test_completion_at_target_awards_bonus_once(db, tenant, member):
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, target=3)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    for back in (2, 1):  # two earlier days already logged
        db.add(MemberChallengeLog(tenant_id=tenant.id, member_challenge_id=mc_id,
                                  day=(rewards.today_eat() - timedelta(days=back)).isoformat(), source="self_report"))
    db.commit()
    result = challenges.log_today(db, tenant.id, member.id, mc_id)
    db.commit()
    assert result["completed"] is True and result["points"] == 10 + 50
    assert challenges.log_today.__name__  # completed challenge can't be logged again:
    with pytest.raises(wb.WellbeingError):
        challenges.log_today(db, tenant.id, member.id, mc_id)
    assert _points(db, member) == 60


async def test_checkin_tracked_challenge_counts_automatically_and_refuses_manual_log(db, tenant, member):
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, "sleep", tracking="checkin", target=2)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    with pytest.raises(wb.WellbeingError):
        challenges.log_today(db, tenant.id, member.id, mc_id)
    wb.save_checkin(db, tenant.id, member.id, mood=3, energy=3, sleep=3)
    db.commit()
    assert challenges.my_challenges(db, tenant.id, member.id)[0]["logged_days"] == 1


async def test_joining_after_todays_checkin_counts_today(db, tenant, member):
    _consent(db, tenant, member)
    wb.save_checkin(db, tenant.id, member.id, mood=3, energy=3, sleep=3)
    db.commit()
    ch = _challenge(db, tenant, "sleep2", tracking="checkin", target=3)
    assert challenges.join(db, tenant.id, member.id, ch.code)["logged_days"] == 1


async def test_expired_window_ends_neutrally_without_completion(db, tenant, member):
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, duration=3, target=3)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    mc = db.get(MemberChallenge, mc_id)
    mc.start_date = mc.start_date - timedelta(days=10)
    db.commit()
    assert challenges.my_challenges(db, tenant.id, member.id) == []
    assert db.get(MemberChallenge, mc_id).status == "ended"
    assert _points(db, member) == 0


async def test_member_cannot_log_or_leave_someone_elses_challenge(db, tenant, member, other_member):
    for m in (member, other_member):
        _consent(db, tenant, m)
    ch = _challenge(db, tenant)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    with pytest.raises(wb.WellbeingError):
        challenges.log_today(db, tenant.id, other_member.id, mc_id)
    with pytest.raises(wb.WellbeingError):
        challenges.leave(db, tenant.id, other_member.id, mc_id)


async def test_tools_round_trip_and_rewards_summary(db, tenant, member):
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, target=5)
    ctx = _ctx(db, tenant, member)
    joined = await join_wellbeing_challenge(ctx, {"code": ch.code})
    logged = await log_challenge_progress(ctx, {"member_challenge_id": joined["challenge"]["id"]})
    assert logged["points"] == 10
    assert "error" in await log_challenge_progress(ctx, {"member_challenge_id": "not-a-uuid"})
    summary = await get_my_rewards(ctx, {})
    assert summary["points"] == 10 and summary["streak_days"] == 1
    assert summary["active_challenges"][0]["logged_days"] == 1
    assert {b["code"]: b["earned"] for b in summary["badges"]}["first_checkin"] is False  # derived, not granted


async def test_badges_are_derived_from_recorded_data(db, tenant, member):
    _consent(db, tenant, member)
    assert not any(b["earned"] for b in rewards.summary(db, tenant.id, member.id)["badges"])
    wb.save_checkin(db, tenant.id, member.id, mood=3, energy=3, sleep=3)
    db.commit()
    earned = {b["code"] for b in rewards.summary(db, tenant.id, member.id)["badges"] if b["earned"]}
    assert earned == {"first_checkin"}


async def test_erase_removes_challenges_points_and_jobs(db, tenant, member):
    _consent(db, tenant, member)
    ch = _challenge(db, tenant)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    challenges.log_today(db, tenant.id, member.id, mc_id)
    db.commit()
    wb.withdraw_profiling_consent(db, tenant.id, member.id, erase=True)
    db.commit()
    assert db.query(MemberChallenge).filter(MemberChallenge.member_id == member.id).count() == 0
    assert db.query(MemberChallengeLog).filter(MemberChallengeLog.member_challenge_id == mc_id).count() == 0
    assert db.query(PointsLedger).filter(PointsLedger.member_id == member.id).count() == 0
    assert db.query(EngagementJob).filter(EngagementJob.member_id == member.id).count() == 0


async def test_withdraw_without_erase_leaves_challenges_but_stops_them(db, tenant, member):
    _consent(db, tenant, member)
    ch = _challenge(db, tenant)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    db.commit()
    wb.withdraw_profiling_consent(db, tenant.id, member.id, erase=False)
    db.commit()
    assert db.get(MemberChallenge, mc_id).status == "left"
    assert db.query(EngagementJob).filter(EngagementJob.member_id == member.id, EngagementJob.status == "pending").count() == 0


# ---- daily follow-up ----------------------------------------------------------------

def _due(db, tenant_id):
    for j in db.query(EngagementJob).filter(EngagementJob.tenant_id == tenant_id, EngagementJob.status == "pending"):
        j.run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()


async def test_daily_nudge_posts_message_and_generic_notification_then_reschedules(db, tenant, member, monkeypatch):
    user = _user(db, tenant, member)
    _consent(db, tenant, member, reminders=True)
    ch = _challenge(db, tenant, target=5)
    challenges.join(db, tenant.id, member.id, ch.code)
    db.commit()
    # The job normally runs at its scheduled time; here it is forced early, so move the clock past it
    # (otherwise "tomorrow's" nudge has the same date, and so the same dedupe key, as the one being run).
    real_now = datetime.now(timezone.utc)
    monkeypatch.setattr(engagement, "_now", lambda: real_now + timedelta(days=2))
    # Large batch: shifting the clock makes every job left over from other tests due too, and the
    # default batch of 20 could otherwise be filled before this test's own job is reached.
    await engagement.run_due_jobs(SessionLocal, limit=5000)
    db.expire_all()
    texts = [m.content for m in db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id)]
    assert any(f"Challenge: {ch.title}" in t and "day 1 of 7" in t for t in texts)
    notes = [n for n in db.query(Notification).filter(Notification.user_id == user.id, Notification.type == NotificationType.WELLNESS_REMINDER)]
    assert notes and all(ch.title not in (n.title + n.body) for n in notes)  # generic, no content
    assert db.query(EngagementJob).filter(EngagementJob.kind == "challenge_checkin", EngagementJob.member_id == member.id, EngagementJob.status == "pending").count() == 1


async def test_daily_nudge_skipped_after_leaving_a_challenge(db, tenant, member):
    """The once-a-day 'you haven't logged yet' nudge never fires for a
    challenge the member has left - logging the OTHER one still gets its own
    same-day encouragement message, which is expected, not the daily nudge."""
    _user(db, tenant, member)
    _consent(db, tenant, member)
    a, b = _challenge(db, tenant, "a"), _challenge(db, tenant, "b")
    mc_a = uuid.UUID(challenges.join(db, tenant.id, member.id, a.code)["id"])
    mc_b = uuid.UUID(challenges.join(db, tenant.id, member.id, b.code)["id"])
    challenges.leave(db, tenant.id, member.id, mc_a)
    challenges.log_today(db, tenant.id, member.id, mc_b)
    db.commit()
    _due(db, tenant.id)
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    msgs = db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).all()
    assert len(msgs) == 1 and a.title not in msgs[0].content and b.title in msgs[0].content


async def test_completing_a_journey_awards_points_once(db, tenant, member):
    _user(db, tenant, member)
    _consent(db, tenant, member)
    journeys_api.start(db, tenant.id, member.id, "sleep_7day")
    db.commit()
    _due(db, tenant.id)
    for _ in range(2):  # a second pass must not award again
        await engagement.run_due_jobs(SessionLocal)
    assert _points(db, member) == 40


# ---- completion follow-up message -----------------------------------------

async def test_completing_a_challenge_queues_a_followup_message_with_real_stats(db, tenant, member):
    user = _user(db, tenant, member)
    _consent(db, tenant, member)
    finishing = _challenge(db, tenant, "finish", target=1)  # one day logs it straight to completion
    other = _challenge(db, tenant, "other")  # something left to suggest
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, finishing.code)["id"])
    result = challenges.log_today(db, tenant.id, member.id, mc_id)
    db.commit()
    assert result["completed"] is True

    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    msgs = db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).all()
    assert len(msgs) == 1
    text = msgs[0].content
    assert finishing.title in text and "1 of 1" in text and "60 points" in text  # 10 for the day + 50 completion bonus
    assert other.title in text  # a real, still-available challenge is suggested
    notes = [n for n in db.query(Notification).filter(Notification.user_id == user.id) if n.type == NotificationType.WELLNESS_REMINDER]
    assert notes == []  # reminders were never turned on for this test, so no notification either


async def test_completion_message_mentions_the_badge(db, tenant, member):
    _user(db, tenant, member)
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, "badged", target=1)
    ch.badge = "Test Badge"
    db.commit()
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    challenges.log_today(db, tenant.id, member.id, mc_id)
    db.commit()
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    msg = db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).one()
    assert "Test Badge" in msg.content


async def test_completion_followup_only_sends_once_even_if_the_job_reruns(db, tenant, member):
    _user(db, tenant, member)
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, "once", target=1)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    challenges.log_today(db, tenant.id, member.id, mc_id)
    db.commit()
    for _ in range(2):
        await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    assert db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).count() == 1


async def test_no_followup_without_wellness_chat_consent(db, tenant, member):
    # profiling consent given, but the member never agreed to use the chat itself
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, "nochat", target=1)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    challenges.log_today(db, tenant.id, member.id, mc_id)
    db.commit()
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    assert db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).count() == 0


async def test_completing_via_the_chat_tool_does_not_duplicate_the_followup(db, tenant, member):
    """Completing through the AI gives the model the same result a same-turn
    reply can react to directly, so no async chat message should ALSO be
    queued - that would just repeat what the model already said."""
    _user(db, tenant, member)
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, "viachat", target=1)
    ctx = ToolContext(db, tenant_id=tenant.id, user_id=uuid.uuid4(), member=member)
    joined = await join_wellbeing_challenge(ctx, {"code": ch.code})
    logged = await log_challenge_progress(ctx, {"member_challenge_id": joined["challenge"]["id"]})
    assert logged["completed"] is True and logged["points"] == 60  # the model reacts to this directly
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    assert db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).count() == 0


async def test_completing_via_the_ui_or_api_still_gets_the_async_followup(db, tenant, member):
    """Unlike the chat path, logging through the REST endpoint (My Wellbeing
    page) has no live turn to react in, so it DOES need the async message."""
    _user(db, tenant, member)
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, "viaapi", target=1)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    assert challenges.log_today(db, tenant.id, member.id, mc_id)["completed"] is True
    db.commit()
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    assert db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).count() == 1


async def test_no_suggestion_text_when_nothing_else_is_available(db, tenant, member):
    _user(db, tenant, member)
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, "lonely", target=1)  # the only approved challenge in this tenant
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    challenges.log_today(db, tenant.id, member.id, mc_id)
    db.commit()
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    msg = db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).one()
    assert "keep going" not in msg.content


# ---- daily encouragement and the gentle missed-day check-in -------------------

async def test_logging_a_non_final_day_gets_same_day_encouragement(db, tenant, member):
    _user(db, tenant, member)
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, "encourage", target=3)  # won't complete on day 1
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    result = challenges.log_today(db, tenant.id, member.id, mc_id)
    db.commit()
    assert result["completed"] is False
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    msg = db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).one()
    assert ch.title in msg.content and "1 of 3" in msg.content and "2 more" in msg.content


async def test_second_to_last_day_says_one_more_not_two(db, tenant, member):
    _user(db, tenant, member)
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, "almost", target=2)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    challenges.log_today(db, tenant.id, member.id, mc_id)
    db.commit()
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    msg = db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).one()
    assert "one more to go" in msg.content


async def test_checkin_tracked_challenge_also_gets_encouragement(db, tenant, member):
    _user(db, tenant, member)
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, "autolog", tracking="checkin", target=3)
    challenges.join(db, tenant.id, member.id, ch.code)
    wb.save_checkin(db, tenant.id, member.id, mood=3, energy=3, sleep=3)
    db.commit()
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    assert db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).count() == 1


async def test_only_the_completion_message_fires_on_the_final_day_not_both(db, tenant, member):
    _user(db, tenant, member)
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, "final", target=1)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    challenges.log_today(db, tenant.id, member.id, mc_id)
    db.commit()
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    msgs = db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).all()
    assert len(msgs) == 1 and "completed" in msgs[0].content.lower()


async def test_missed_yesterday_gets_a_gentle_not_accusatory_checkin(db, tenant, member):
    _user(db, tenant, member)
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, "gap", target=5)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    mc = db.get(MemberChallenge, mc_id)
    mc.start_date = mc.start_date - timedelta(days=1)  # we're now on day 2, nothing logged for day 1
    db.commit()
    _due(db, tenant.id)
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    msg = db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).one()
    text = msg.content.lower()
    assert "no worries" in text and "something making it tricky" in text
    for harsh in ("why didn't you", "why did you", "you missed", "you failed"):
        assert harsh not in text


async def test_logging_today_after_a_gap_gets_the_plain_nudge_not_the_gap_message(db, tenant, member):
    """Once today is logged there's nothing to check in about - the ordinary
    encouragement message covers it, not the missed-day wording."""
    _user(db, tenant, member)
    _consent(db, tenant, member)
    ch = _challenge(db, tenant, "recovered", target=5)
    mc_id = uuid.UUID(challenges.join(db, tenant.id, member.id, ch.code)["id"])
    mc = db.get(MemberChallenge, mc_id)
    mc.start_date = mc.start_date - timedelta(days=1)
    db.commit()
    challenges.log_today(db, tenant.id, member.id, mc_id)
    db.commit()
    await engagement.run_due_jobs(SessionLocal)
    db.expire_all()
    msgs = [m.content.lower() for m in db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id)]
    assert not any("no worries" in m for m in msgs)
