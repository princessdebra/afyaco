"""Workout reminders in the wellness chat, and the Live Form Coach agent.

The agent's conversational quality is not asserted here (that needs a live
model and would be flaky); what IS asserted is the part that has to be right
every time - that an action it proposes can only ever name a plan the member
actually owns.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models.health_ai import HealthAIEntry
from app.models.user import User, UserRole
from app.models.wellbeing import EngagementJob
from app.models.wellness import WellnessConversation, WellnessMessage
from app.services import engagement
from app.services import wellbeing as wb

pytestmark = pytest.mark.asyncio


def _plan(db, tenant, member, *, kind="coach", days_per_week=3, days=2, created_at=None):
    entry = HealthAIEntry(
        tenant_id=tenant.id, member_id=member.id, kind=kind,
        title=f"Body recomposition · advanced · {days_per_week}×/week",
        request={"kind": kind, "days_per_week": days_per_week, "goal": "Body recomposition"},
        result={"weekly_plan": [
            {"day": f"Day {i + 1}", "focus": "Glutes & Core",
             "exercises": [{"name": "Hip Thrust", "sets": 4, "reps": "10", "rest_seconds": 60}]}
            for i in range(days)
        ]},
    )
    db.add(entry)
    db.flush()
    if created_at is not None:
        entry.created_at = created_at
    db.commit()
    return entry


def _chat_user(db, tenant, member, *, consented=True):
    u = User(
        tenant_id=tenant.id, email=f"m-{uuid.uuid4().hex[:6]}@t.test", password_hash="x", role=UserRole.MEMBER,
        full_name="M", member_id=member.id,
        wellness_consent_at=datetime.now(timezone.utc) if consented else None,
    )
    db.add(u)
    db.commit()
    return u


def _messages(db, tenant):
    return db.query(WellnessMessage).filter(WellnessMessage.tenant_id == tenant.id).all()


# ---- scheduling ------------------------------------------------------------

async def test_no_plan_means_no_reminder_is_scheduled(db, tenant, member):
    assert engagement.schedule_workout_reminder(db, tenant.id, member.id) is None
    assert db.query(EngagementJob).filter(
        EngagementJob.tenant_id == tenant.id, EngagementJob.kind == "workout_reminder",
    ).count() == 0


async def test_reminder_gap_follows_the_plans_own_frequency(db, tenant, member):
    # A 4-day plan is nudged about every other day; a 1-day plan far less often.
    assert engagement._reminder_gap_days(_plan(db, tenant, member, days_per_week=4)) == 2
    assert engagement._reminder_gap_days(_plan(db, tenant, member, days_per_week=1)) == 7
    # Never daily, even for someone training every day.
    assert engagement._reminder_gap_days(_plan(db, tenant, member, days_per_week=7)) == 2


async def test_scheduling_twice_in_a_day_only_queues_one(db, tenant, member):
    _plan(db, tenant, member)
    engagement.schedule_workout_reminder(db, tenant.id, member.id)
    engagement.schedule_workout_reminder(db, tenant.id, member.id)
    db.commit()
    assert db.query(EngagementJob).filter(
        EngagementJob.tenant_id == tenant.id, EngagementJob.member_id == member.id,
        EngagementJob.kind == "workout_reminder",
    ).count() == 1


# ---- the reminder itself ---------------------------------------------------

async def test_reminder_lands_in_the_activity_thread_with_a_link_to_the_coach(db, tenant, member):
    _chat_user(db, tenant, member)
    wb.give_profiling_consent(db, tenant.id, member.id)
    plan = _plan(db, tenant, member, kind="gym")
    job = engagement.schedule_workout_reminder(db, tenant.id, member.id)
    job.run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    await engagement.run_due_jobs(engagement.SessionLocal)
    db.expire_all()

    msg = _messages(db, tenant)[0]
    assert plan.title in msg.content
    assert "gym plan" in msg.content
    assert msg.actions == [{"label": "Open Live Form Coach", "href": "/portal/my-health?tab=form"}]
    thread = db.get(WellnessConversation, msg.conversation_id)
    assert thread.kind == "activity"  # a nudge must not interrupt their own chat


async def test_reminder_schedules_the_next_one(db, tenant, member):
    _chat_user(db, tenant, member)
    _plan(db, tenant, member)
    job = engagement.schedule_workout_reminder(db, tenant.id, member.id)
    job.run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    await engagement.run_due_jobs(engagement.SessionLocal)
    db.expire_all()

    pending = db.query(EngagementJob).filter(
        EngagementJob.tenant_id == tenant.id, EngagementJob.member_id == member.id,
        EngagementJob.kind == "workout_reminder", EngagementJob.status == "pending",
    ).count()
    assert pending == 1


async def test_someone_already_training_is_not_nudged(db, tenant, member):
    """Reminding an active member to train is noise - the job stays queued,
    it just doesn't say anything this time."""
    _chat_user(db, tenant, member)
    _plan(db, tenant, member, days_per_week=3)
    db.add(HealthAIEntry(
        tenant_id=tenant.id, member_id=member.id, kind="workout", title="Squat · 3 sets",
        request={"exercise": "squat", "sets": []}, result={},
    ))
    db.commit()
    job = engagement.schedule_workout_reminder(db, tenant.id, member.id)
    job.run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    await engagement.run_due_jobs(engagement.SessionLocal)
    db.expire_all()

    assert _messages(db, tenant) == []
    assert db.query(EngagementJob).filter(
        EngagementJob.tenant_id == tenant.id, EngagementJob.member_id == member.id,
        EngagementJob.kind == "workout_reminder", EngagementJob.status == "pending",
    ).count() == 1


async def test_deleting_the_plan_stops_the_reminders(db, tenant, member):
    """Self-terminating, like the challenge jobs: no plan, no reschedule, so
    nothing has to remember to cancel anything."""
    _chat_user(db, tenant, member)
    plan = _plan(db, tenant, member)
    job = engagement.schedule_workout_reminder(db, tenant.id, member.id)
    job.run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.delete(plan)
    db.commit()

    await engagement.run_due_jobs(engagement.SessionLocal)
    db.expire_all()

    assert _messages(db, tenant) == []
    assert db.query(EngagementJob).filter(
        EngagementJob.tenant_id == tenant.id, EngagementJob.member_id == member.id,
        EngagementJob.kind == "workout_reminder", EngagementJob.status == "pending",
    ).count() == 0


async def test_without_chat_consent_nothing_is_posted(db, tenant, member):
    _chat_user(db, tenant, member, consented=False)
    _plan(db, tenant, member)
    job = engagement.schedule_workout_reminder(db, tenant.id, member.id)
    job.run_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    await engagement.run_due_jobs(engagement.SessionLocal)
    db.expire_all()

    assert _messages(db, tenant) == []
    assert db.query(WellnessConversation).filter(WellnessConversation.tenant_id == tenant.id).count() == 0


# ---- the Live Form Coach agent --------------------------------------------

async def test_coach_offers_the_members_own_plans_without_calling_the_model(db, tenant, member):
    """The opening turn is written server-side, so the page greets correctly
    even when the gateway is down."""
    from types import SimpleNamespace

    from app.api.v1.health_ai import CoachChatIn, coach_chat

    _chat_user(db, tenant, member)
    plan = _plan(db, tenant, member, kind="gym", days=3)
    current = SimpleNamespace(tenant_id=tenant.id, user_id=db.query(User).filter(User.member_id == member.id).first().id)

    out = await coach_chat(CoachChatIn(messages=[]), db=db, current=current)
    assert plan.title in out["reply"] and "gym plan" in out["reply"]
    assert out["action"] is None
    assert len(out["options"]) == 4  # three days plus the free-session escape
    assert [p["id"] for p in out["plans"]] == [str(plan.id)]


async def test_coach_greets_a_member_with_no_plan(db, tenant, member):
    from types import SimpleNamespace

    from app.api.v1.health_ai import CoachChatIn, coach_chat

    _chat_user(db, tenant, member)
    current = SimpleNamespace(tenant_id=tenant.id, user_id=db.query(User).filter(User.member_id == member.id).first().id)

    out = await coach_chat(CoachChatIn(messages=[]), db=db, current=current)
    assert "haven't built a plan" in out["reply"]
    assert out["plans"] == []


async def test_an_incomplete_plan_is_not_offered(db, tenant, member):
    from app.api.v1.health_ai import _coach_plans

    db.add(HealthAIEntry(
        tenant_id=tenant.id, member_id=member.id, kind="coach", title="Empty", request={}, result={"weekly_plan": []},
    ))
    db.commit()
    assert _coach_plans(db, member) == []


async def test_the_agent_cannot_start_a_plan_the_member_does_not_own(db, tenant, member, other_member):
    """The guarantee this whole endpoint rests on: whatever the model says,
    the action handed back can only name this member's own plans."""
    from app.api.v1.health_ai import _coach_plans, _validate_action

    mine = _plan(db, tenant, member)
    theirs = _plan(db, tenant, other_member)
    plans = _coach_plans(db, member)

    assert _validate_action({"type": "start_plan", "plan_id": str(mine.id), "day_index": 1}, plans) == {
        "type": "start_plan", "plan_id": str(mine.id), "day_index": 1,
    }
    # Someone else's plan, a made-up one, and a day that doesn't exist.
    assert _validate_action({"type": "start_plan", "plan_id": str(theirs.id), "day_index": 0}, plans) is None
    assert _validate_action({"type": "start_plan", "plan_id": str(uuid.uuid4()), "day_index": 0}, plans) is None
    assert _validate_action({"type": "start_plan", "plan_id": str(mine.id), "day_index": 9}, plans) is None
    assert _validate_action({"type": "start_plan", "plan_id": str(mine.id), "day_index": -1}, plans) is None


async def test_free_session_actions_are_limited_to_known_exercises(db, tenant, member):
    from app.api.v1.health_ai import _validate_action

    assert _validate_action({"type": "free_session", "exercise": "squat"}, []) == {
        "type": "free_session", "exercise": "squat",
    }
    assert _validate_action({"type": "free_session", "exercise": "backflip"}, []) is None
    assert _validate_action({"type": "teleport", "exercise": "squat"}, []) is None
    assert _validate_action("start everything", []) is None
    assert _validate_action(None, []) is None


# ---- saving a generically-counted exercise ---------------------------------

async def test_generic_exercise_is_saved_under_its_real_name(db, tenant, member, monkeypatch):
    """A movement with no form rules is still counted and still belongs in
    history - as "Bird-Dog", not as "Exercise"."""
    from types import SimpleNamespace

    from app.api.v1 import health_ai

    captured = {}

    async def fake_ask(messages, **kw):
        captured["request"] = messages[-1]["content"]
        return {"headline": "Nice work", "went_well": [], "work_on": [], "next_session": ""}

    monkeypatch.setattr(health_ai, "_ask", fake_ask)
    _chat_user(db, tenant, member)
    current = SimpleNamespace(
        tenant_id=tenant.id, user_id=db.query(User).filter(User.member_id == member.id).first().id,
    )
    payload = health_ai.WorkoutSessionIn(
        exercise="generic", label="Bird-Dog",
        sets=[{"reps": 12, "target_reps": 12, "duration_s": 40, "not_counted": 0, "issues": {}}],
    )
    out = await health_ai.workout_session(payload, db=db, current=current)

    assert "Bird-Dog" in out["entry"]["title"]
    assert "Exercise:" in captured["request"] and "Bird-Dog" in captured["request"]
    # The debrief must be told there is no posture data, or it invents some.
    assert "NO form analysis" in captured["request"]


async def test_generic_hold_is_recorded_in_seconds(db, tenant, member, monkeypatch):
    from types import SimpleNamespace

    from app.api.v1 import health_ai

    async def fake_ask(messages, **kw):
        return {}

    monkeypatch.setattr(health_ai, "_ask", fake_ask)
    _chat_user(db, tenant, member)
    current = SimpleNamespace(
        tenant_id=tenant.id, user_id=db.query(User).filter(User.member_id == member.id).first().id,
    )
    payload = health_ai.WorkoutSessionIn(
        exercise="generic_hold", label="Side Plank",
        sets=[{"reps": 45, "target_reps": 45, "duration_s": 45, "not_counted": 0, "issues": {}}],
    )
    out = await health_ai.workout_session(payload, db=db, current=current)
    assert "Side Plank" in out["entry"]["title"] and "45 seconds" in out["entry"]["title"]


async def test_a_label_cannot_rename_a_real_exercise(db, tenant, member, monkeypatch):
    """`label` only applies to the generic trackers - a squat is a squat, so
    the client can't relabel tracked form data as something else."""
    from types import SimpleNamespace

    from app.api.v1 import health_ai

    async def fake_ask(messages, **kw):
        return {}

    monkeypatch.setattr(health_ai, "_ask", fake_ask)
    _chat_user(db, tenant, member)
    current = SimpleNamespace(
        tenant_id=tenant.id, user_id=db.query(User).filter(User.member_id == member.id).first().id,
    )
    payload = health_ai.WorkoutSessionIn(
        exercise="squat", label="Totally Not A Squat",
        sets=[{"reps": 5, "target_reps": 5, "duration_s": 20, "not_counted": 0, "issues": {}}],
    )
    out = await health_ai.workout_session(payload, db=db, current=current)
    assert out["entry"]["title"].startswith("Squat")


# ---- the coach mid-workout -------------------------------------------------

async def test_mid_workout_actions_are_refused_outside_a_session(db, tenant, member):
    """skip_exercise / end_workout only mean anything while a set is running.
    Outside one the setup page has no session to act on, so they are dropped
    rather than handed over."""
    from app.api.v1.health_ai import _validate_action

    for kind in ("skip_exercise", "end_workout"):
        assert _validate_action({"type": kind}, [], in_session=True) == {"type": kind}
        assert _validate_action({"type": kind}, [], in_session=False) is None


async def test_opening_mid_set_does_not_ask_what_to_train(db, tenant, member):
    """Opened between reps, the agent must pick up where the member actually
    is - not greet them as though they were choosing a workout."""
    from types import SimpleNamespace

    from app.api.v1.health_ai import CoachChatIn, CoachSessionIn, coach_chat

    _chat_user(db, tenant, member)
    _plan(db, tenant, member)
    current = SimpleNamespace(
        tenant_id=tenant.id, user_id=db.query(User).filter(User.member_id == member.id).first().id,
    )
    out = await coach_chat(
        CoachChatIn(messages=[], session=CoachSessionIn(exercise="Goblet Squat", set_number=2, total_sets=4)),
        db=db, current=current,
    )
    assert "Goblet Squat" in out["reply"] and "set 2 of 4" in out["reply"]
    assert "Ready to train" not in out["reply"]
    assert "Something hurts" in out["options"]
    assert out["action"] is None
