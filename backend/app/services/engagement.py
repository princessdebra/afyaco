"""Background engagement: the service decides WHEN something should happen;
the chatbot handles the conversation. Jobs live in engagement_jobs (durable,
idempotent via dedupe_key) and are claimed with FOR UPDATE SKIP LOCKED, so
more than one worker can run this loop without double-sending.

Delivery is in-app only (notification bell + a message waiting in the
member's wellness chat). There is no phone push channel yet. Notification
text is deliberately generic - it never carries wellbeing content, so
nothing sensitive can show on a screen.
"""
import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.models.member import Member
from app.models.notification import NotificationType
from app.models.user import User, UserRole
from app.models.wellbeing import EngagementJob, HumanSupportRequest, MemberWellbeingProfile, WellbeingJourney
from app.models.wellness import (
    WellnessConversation, WellnessConversationStatus, WellnessMessage, WellnessMessageRole,
)
from app.services import notifications as notification_service
from app.services import wellbeing as wellbeing_service
from app.services.wellness_hub import hub

logger = logging.getLogger("afyaco.engagement")

EAT = timezone(timedelta(hours=3))
POLL_SECONDS = 60
MAX_ATTEMPTS = 3
STALE_RUNNING = timedelta(minutes=10)
OPEN_CHAT_LINK = "/portal?open=wellness"
# Where a workout reminder sends the member: the Live Form Coach tab, which
# offers to run the plan they already built (see api/v1/health_ai.py).
LIVE_COACH_LINK = "/portal/my-health?tab=form"
WORKOUT_REMINDER_HOUR = 17  # late afternoon EAT - after work, before evening


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---- scheduling helpers ----------------------------------------------------

def next_run_at(hour: int, after: datetime | None = None) -> datetime:
    """Next occurrence of `hour`:00 East Africa Time strictly after `after`."""
    after = (after or _now()).astimezone(EAT)
    candidate = after.replace(hour=hour, minute=0, second=0, microsecond=0)
    if candidate <= after:
        candidate += timedelta(days=1)
    return candidate.astimezone(timezone.utc)


def eat_midnight(moment: datetime | None = None) -> datetime:
    local = (moment or _now()).astimezone(EAT).replace(hour=0, minute=0, second=0, microsecond=0)
    return local.astimezone(timezone.utc)


def enqueue(
    db: Session, *, tenant_id: uuid.UUID, member_id: uuid.UUID | None, kind: str, run_at: datetime,
    dedupe_key: str, payload: dict | None = None,
) -> EngagementJob | None:
    """Idempotent: returns None if a job with this dedupe_key already exists."""
    if db.query(EngagementJob.id).filter(EngagementJob.dedupe_key == dedupe_key).first():
        return None
    job = EngagementJob(
        tenant_id=tenant_id, member_id=member_id, kind=kind, run_at=run_at, status="pending",
        payload=payload, dedupe_key=dedupe_key,
    )
    db.add(job)
    db.flush()
    return job


def cancel_member_jobs(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, kinds: tuple[str, ...] | None = None) -> int:
    q = db.query(EngagementJob).filter(
        EngagementJob.tenant_id == tenant_id, EngagementJob.member_id == member_id,
        EngagementJob.status.in_(("pending", "running")),
    )
    if kinds:
        q = q.filter(EngagementJob.kind.in_(kinds))
    rows = q.all()
    for row in rows:
        row.status = "skipped"
        row.last_error = "cancelled"
    db.flush()
    return len(rows)


def schedule_checkin_reminder(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> EngagementJob | None:
    profile = wellbeing_service.get_profile(db, tenant_id, member_id)
    if not (profile and profile.profiling_consent_at and profile.reminders_consent_at):
        return None
    run_at = next_run_at(profile.reminder_hour)
    key = f"checkin:{member_id}:{run_at.astimezone(EAT).date().isoformat()}"
    return enqueue(db, tenant_id=tenant_id, member_id=member_id, kind="checkin_reminder", run_at=run_at, dedupe_key=key)


def schedule_support_escalation(db: Session, request: HumanSupportRequest) -> None:
    enqueue(
        db, tenant_id=request.tenant_id, member_id=request.member_id, kind="support_escalation",
        run_at=request.due_by, dedupe_key=f"escalate:{request.id}", payload={"request_id": str(request.id)},
    )


def schedule_challenge_checkin(db: Session, mc, hour: int) -> None:
    """Daily follow-up while a challenge is active (first one at the member's
    reminder hour, not the moment they join)."""
    run_at = next_run_at(hour)
    enqueue(
        db, tenant_id=mc.tenant_id, member_id=mc.member_id, kind="challenge_checkin", run_at=run_at,
        dedupe_key=f"challenge:{mc.id}:{run_at.astimezone(EAT).date().isoformat()}", payload={"mc_id": str(mc.id)},
    )


def schedule_weekly_reflection_prompts(db: Session) -> None:
    """Queues this week's reflection prompt, conversationally, for every
    member whose reflection is due - gated by get_reflection_status(), so
    re-running this every loop tick only ever enqueues once per member per
    ISO week (the dedupe_key also includes the week as a second guard)."""
    from app.models.wellbeing import MemberWellbeingProfile
    from app.services import wellbeing as wb

    week = wb._week_start()
    for profile in db.query(MemberWellbeingProfile).filter(MemberWellbeingProfile.profiling_consent_at.isnot(None)):
        if not wb.get_reflection_status(db, profile.tenant_id, profile.member_id)["due"]:
            continue
        enqueue(
            db, tenant_id=profile.tenant_id, member_id=profile.member_id, kind="weekly_reflection_prompt",
            run_at=next_run_at(profile.reminder_hour), dedupe_key=f"weeklyrefl:{profile.member_id}:{week}",
        )


def latest_fitness_plan(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID):
    """The member's most recent Home ("coach") or Gym plan, or None. Shared by
    the reminder job and the Live Form Coach agent so both see the same plan."""
    from app.models.health_ai import HealthAIEntry

    return (
        db.query(HealthAIEntry)
        .filter(
            HealthAIEntry.tenant_id == tenant_id, HealthAIEntry.member_id == member_id,
            HealthAIEntry.kind.in_(("coach", "gym")),
        )
        .order_by(HealthAIEntry.created_at.desc())
        .first()
    )


def _reminder_gap_days(plan) -> int:
    """How many days to leave between workout nudges, from the plan's own
    training frequency: a 4-day plan is reminded roughly every other day, a
    2-day plan every three or four. Capped so nobody is nudged daily."""
    per_week = int(((plan.request or {}).get("days_per_week")) or 3)
    per_week = max(1, min(7, per_week))
    return max(2, round(7 / per_week))


def schedule_workout_reminder(
    db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, *, after: datetime | None = None,
) -> EngagementJob | None:
    """Queues the next workout nudge. Idempotent per member per day, and a
    no-op if they have no fitness plan - there is nothing to remind them of."""
    plan = latest_fitness_plan(db, tenant_id, member_id)
    if plan is None:
        return None
    # One outstanding nudge at a time, which is the real intent - deduping on
    # a date instead would make a job that fires early or late unable to
    # queue its own successor, silently ending the chain. The job running this
    # is 'running', not 'pending', so a reschedule from the handler always lands.
    existing = db.query(EngagementJob.id).filter(
        EngagementJob.tenant_id == tenant_id, EngagementJob.member_id == member_id,
        EngagementJob.kind == "workout_reminder", EngagementJob.status == "pending",
    ).first()
    if existing:
        return None
    base = (after or _now()) + timedelta(days=_reminder_gap_days(plan) - 1)
    run_at = next_run_at(WORKOUT_REMINDER_HOUR, after=base)
    return enqueue(
        db, tenant_id=tenant_id, member_id=member_id, kind="workout_reminder", run_at=run_at,
        dedupe_key=f"workout:{member_id}:{uuid.uuid4().hex[:12]}",
    )


def schedule_retention_sweeps(db: Session) -> None:
    """Ensures each tenant has its daily retention sweep queued (idempotent)."""
    from app.core.config import settings
    from app.models.tenant import Tenant

    run_at = next_run_at(settings.wellness_retention_sweep_hour)
    for (tenant_id,) in db.query(Tenant.id):
        enqueue(
            db, tenant_id=tenant_id, member_id=None, kind="retention_sweep", run_at=run_at,
            dedupe_key=f"retention:{tenant_id}:{run_at.astimezone(EAT).date().isoformat()}",
        )


def schedule_unreviewed_crisis_alerts(db: Session) -> int:
    """Queues the first 'still unreviewed' alert for every unacknowledged crisis
    flag that does not have one yet. Scanning (rather than hooking flag
    creation) also covers flags that predate this feature. Idempotent."""
    from app.core.config import settings
    from app.models.wellness import CrisisFlag

    queued = 0
    for flag in db.query(CrisisFlag).filter(CrisisFlag.acknowledged_at.is_(None)):
        run_at = max(_now(), flag.flagged_at + timedelta(minutes=settings.crisis_unreviewed_alert_minutes))
        if enqueue(
            db, tenant_id=flag.tenant_id, member_id=None, kind="crisis_unreviewed", run_at=run_at,
            dedupe_key=f"crisisalert:{flag.id}:0", payload={"flag_id": str(flag.id), "n": 0},
        ):
            queued += 1
    return queued


def schedule_journey(db: Session, journey: WellbeingJourney, hour: int) -> None:
    """Day 1 runs now; later days run at the member's chosen hour (EAT)."""
    for day in range(7):
        if day == 0:
            run_at = _now()
        else:
            run_at = (journey.start_date.astimezone(EAT) + timedelta(days=day)).replace(hour=hour).astimezone(timezone.utc)
        enqueue(
            db, tenant_id=journey.tenant_id, member_id=journey.member_id, kind="journey_step", run_at=run_at,
            dedupe_key=f"journey:{journey.id}:{day}", payload={"journey_id": str(journey.id), "day": day},
        )


# ---- delivery helpers ------------------------------------------------------

def _member_users(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID) -> list[User]:
    return db.query(User).filter(User.tenant_id == tenant_id, User.member_id == member_id).all()


async def _notify_member(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, title: str, body: str) -> None:
    for user in _member_users(db, tenant_id, member_id):
        await notification_service.notify(
            db, tenant_id=tenant_id, user_id=user.id, type=NotificationType.WELLNESS_REMINDER,
            title=title, body=body, link=OPEN_CHAT_LINK,
        )


CONVERSATION_KINDS = ("general", "activity", "reflection")


def thread_for(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, kind: str) -> WellnessConversation | None:
    """The member's live thread of this kind, created if they have consented
    to the chat and it doesn't exist yet. Returns None without that consent -
    there is nowhere to put a message, and creating a thread would imply one."""
    if kind not in CONVERSATION_KINDS:
        kind = "general"
    users = [u for u in _member_users(db, tenant_id, member_id) if u.wellness_consent_at]
    if not users:
        return None
    conversation = (
        db.query(WellnessConversation)
        .filter(
            WellnessConversation.tenant_id == tenant_id, WellnessConversation.member_id == member_id,
            WellnessConversation.kind == kind,
            WellnessConversation.status != WellnessConversationStatus.CLOSED,
        )
        .order_by(WellnessConversation.created_at.desc())
        .first()
    )
    if conversation is None:
        conversation = WellnessConversation(
            tenant_id=tenant_id, member_id=member_id, kind=kind, status=WellnessConversationStatus.ACTIVE,
            consent_captured_at=users[0].wellness_consent_at,
        )
        db.add(conversation)
        db.flush()
    return conversation


async def post_assistant_message(
    db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, text: str, *, kind: str = "general",
    actions: list[dict] | None = None,
) -> bool:
    """Puts a message in the member's thread of this kind (creating it if
    needed) and pushes it live if they have that thread open. Returns False if
    the member has not consented to the chat.

    `actions` are optional buttons rendered under the message, each
    {"label": ..., "href": <in-app path>} - for a message whose whole point is
    to send the member somewhere."""
    conversation = thread_for(db, tenant_id, member_id, kind)
    if conversation is None:
        return False
    message = WellnessMessage(
        tenant_id=tenant_id, conversation_id=conversation.id, role=WellnessMessageRole.ASSISTANT, content=text,
        actions=actions or None,
    )
    db.add(message)
    db.flush()
    await hub.broadcast(conversation.id, {
        "type": "message", "id": str(message.id), "role": "assistant", "content": text,
        "created_at": message.created_at.isoformat(), "crisis_flagged": False,
        "actions": message.actions,
    })
    return True


# ---- job handlers ----------------------------------------------------------
# Each returns "done" or "skipped"; raising means "retry".

async def _handle_checkin_reminder(db: Session, job: EngagementJob) -> str:
    profile = wellbeing_service.get_profile(db, job.tenant_id, job.member_id)
    if not (profile and profile.profiling_consent_at and profile.reminders_consent_at):
        return "skipped"  # consent withdrawn since this was scheduled
    if not wellbeing_service.checked_in_today(db, job.tenant_id, job.member_id):
        await _notify_member(db, job.tenant_id, job.member_id, "Afyaco", "Your daily check-in is ready.")
    # Next day's reminder. Scheduled after delivery so one failure can't create a backlog.
    schedule_checkin_reminder(db, job.tenant_id, job.member_id)
    return "done"


async def _handle_journey_step(db: Session, job: EngagementJob) -> str:
    from app.services import journeys

    journey = db.get(WellbeingJourney, uuid.UUID(job.payload["journey_id"]))
    day = int(job.payload["day"])
    if journey is None or journey.status != "active":
        return "skipped"
    profile = wellbeing_service.get_profile(db, job.tenant_id, job.member_id)
    if not (profile and profile.profiling_consent_at):
        return "skipped"
    text = journeys.build_day_message(db, journey, day)
    if not await post_assistant_message(db, job.tenant_id, job.member_id, text, kind="activity"):
        return "skipped"
    if profile.reminders_consent_at:
        await _notify_member(db, job.tenant_id, job.member_id, "Afyaco", "You have a new message in your wellbeing chat.")
    if day >= 6:
        journey.status = "completed"
        from app.services import rewards

        rewards.award(db, job.tenant_id, job.member_id, "journey_done", f"jdone:{journey.id}")
    return "done"


async def _handle_challenge_checkin(db: Session, job: EngagementJob) -> str:
    from app.models.wellbeing import MemberChallenge, WellbeingChallenge
    from app.services import challenges

    mc = db.get(MemberChallenge, uuid.UUID(job.payload["mc_id"]))
    if mc is None or mc.status != "active":
        return "skipped"
    ch = db.get(WellbeingChallenge, mc.challenge_id)
    challenges.refresh(db, mc, ch)
    profile = wellbeing_service.get_profile(db, job.tenant_id, job.member_id)
    if mc.status != "active" or not (profile and profile.profiling_consent_at):
        return "skipped"
    info = challenges.out(db, mc, ch)
    if not info["logged_today"]:
        how = (
            "Tap 'I did it today' in the panel above, or tell me."
            if ch.tracking == "self_report" else "A quick check-in counts for today."
        )
        activity = info.get("today_activity")
        plan = f" Today: {activity}" if activity else ""
        # A day was skipped entirely (today AND yesterday both unlogged, and
        # there was a yesterday to skip) - check in with curiosity, not
        # pressure. Never framed as "why didn't you" - see coaching prompt's
        # "never shame them about... a missed day" rule.
        if info["day"] > 1 and not challenges._logged_yesterday(db, mc):
            text = (
                f"No worries about yesterday on **{ch.title}** - some days don't go to plan, and that's completely "
                f"fine.{plan} Would you like to try today's step, or is something making it tricky? Happy to "
                f"suggest a different approach if this one isn't working for you."
            )
        else:
            text = (
                f"Challenge: {ch.title} - day {info['day']} of {ch.duration_days} "
                f"({info['logged_days']} of {ch.target_days} days so far).{plan} {how}"
            )
        if await post_assistant_message(db, job.tenant_id, job.member_id, text, kind="activity") and profile.reminders_consent_at:
            await _notify_member(db, job.tenant_id, job.member_id, "Afyaco", "You have a new message in your wellbeing chat.")
    schedule_challenge_checkin(db, mc, profile.reminder_hour)  # tomorrow's; stops once the challenge is no longer active
    return "done"


async def _handle_challenge_day_logged(db: Session, job: EngagementJob) -> str:
    """A short word of encouragement for a day logged that did NOT finish the
    challenge - the completion message (_handle_challenge_completed) covers
    the final day on its own, so this never fires for that one."""
    from app.models.wellbeing import MemberChallenge, WellbeingChallenge
    from app.services import challenges

    mc = db.get(MemberChallenge, uuid.UUID(job.payload["mc_id"]))
    if mc is None:
        return "skipped"
    ch = db.get(WellbeingChallenge, mc.challenge_id)
    profile = wellbeing_service.get_profile(db, job.tenant_id, job.member_id)
    if not (profile and profile.profiling_consent_at):
        return "skipped"
    logged = challenges._logged(db, mc)
    remaining = max(0, ch.target_days - logged)
    text = (
        f"Nice work on **{ch.title}** - that's {logged} of {ch.target_days} days logged"
        + (f", {remaining} more whenever suits you." if remaining > 1 else ", just one more to go!")
        + " How did today's step feel?"
    )
    if not await post_assistant_message(db, job.tenant_id, job.member_id, text, kind="activity"):
        return "skipped"
    if profile.reminders_consent_at:
        await _notify_member(db, job.tenant_id, job.member_id, "Afyaco", "You have a new message in your wellbeing chat.")
    return "done"


async def _handle_challenge_completed(db: Session, job: EngagementJob) -> str:
    from app.models.wellbeing import MemberChallenge, PointsLedger, WellbeingChallenge
    from app.services import challenges

    mc = db.get(MemberChallenge, uuid.UUID(job.payload["mc_id"]))
    if mc is None or mc.status != "completed":
        return "skipped"
    ch = db.get(WellbeingChallenge, mc.challenge_id)
    profile = wellbeing_service.get_profile(db, job.tenant_id, job.member_id)
    if not (profile and profile.profiling_consent_at):
        return "skipped"

    earned = (
        db.query(PointsLedger)
        .filter(
            PointsLedger.tenant_id == job.tenant_id, PointsLedger.member_id == job.member_id,
            PointsLedger.dedupe_key.like(f"cday:{mc.id}:%") | (PointsLedger.dedupe_key == f"cdone:{mc.id}"),
        )
        .all()
    )
    points = sum(p.points for p in earned)
    badge = f" and earned the {ch.badge} badge" if ch.badge else ""
    text = (
        f"Well done — you completed **{ch.title}**. You logged {challenges._logged(db, mc)} of {ch.target_days} "
        f"days{badge}, and picked up {points} points along the way."
    )
    text += " How did it feel completing it?"
    others = challenges.list_available(db, job.tenant_id, job.member_id)[:2]
    if others:
        names = " and ".join(f"“{o['title']}”" for o in others)
        text += f" And if you'd like to keep going, you could try {names} next — just let me know."

    if not await post_assistant_message(db, job.tenant_id, job.member_id, text, kind="activity"):
        return "skipped"  # no chat consent - nowhere to post it
    if profile.reminders_consent_at:
        await _notify_member(db, job.tenant_id, job.member_id, "Afyaco", "You have a new message in your wellbeing chat.")
    return "done"


async def _handle_support_escalation(db: Session, job: EngagementJob) -> str:
    request = db.get(HumanSupportRequest, uuid.UUID(job.payload["request_id"]))
    if request is None or request.status != "open" or request.escalated_at is not None:
        return "skipped"
    request.escalated_at = _now()
    # Wider than the normal responders on purpose: nobody picked it up in time.
    recipients = {u.id for u in wellbeing_service._responders(db, request.tenant_id)}
    recipients |= {u.id for u in db.query(User).filter(User.tenant_id == request.tenant_id, User.role == UserRole.TENANT_ADMIN).all()}
    for user_id in recipients:
        await notification_service.notify(
            db, tenant_id=request.tenant_id, user_id=user_id, type=NotificationType.WELLNESS_SUPPORT,
            title="Overdue member support request",
            body="A member's support request has passed its response time and has not been picked up. Please respond now.",
            link="/provider/wellness-support",
        )
    return "done"


async def _handle_retention_sweep(db: Session, job: EngagementJob) -> str:
    from app.services import retention

    retention.sweep(db, tenant_id=job.tenant_id)  # enforce follows settings.wellness_retention_enforce (default: dry run)
    return "done"


REALERT_INTERVAL = timedelta(hours=1)


async def _handle_crisis_unreviewed(db: Session, job: EngagementJob) -> str:
    from app.core.config import settings
    from app.models.wellness import CrisisFlag

    flag = db.get(CrisisFlag, uuid.UUID(job.payload["flag_id"]))
    if flag is None or flag.acknowledged_at is not None:
        return "skipped"  # reviewed in the meantime - nothing to say
    recipients = {u.id for u in wellbeing_service._responders(db, flag.tenant_id)}
    recipients |= {u.id for u in db.query(User).filter(User.tenant_id == flag.tenant_id, User.role == UserRole.TENANT_ADMIN).all()}
    for user_id in recipients:
        await notification_service.notify(
            db, tenant_id=flag.tenant_id, user_id=user_id, type=NotificationType.WELLNESS_CRISIS,
            title="Wellness case still unreviewed",
            body="A flagged wellness case has not been reviewed yet. Please review it now.",
            link=f"/provider/wellness-flags/{flag.conversation_id}",
        )
    flag.unreviewed_alerts += 1
    if flag.unreviewed_alerts < settings.crisis_unreviewed_max_alerts:
        enqueue(
            db, tenant_id=flag.tenant_id, member_id=None, kind="crisis_unreviewed", run_at=_now() + REALERT_INTERVAL,
            dedupe_key=f"crisisalert:{flag.id}:{flag.unreviewed_alerts}",
            payload={"flag_id": str(flag.id), "n": flag.unreviewed_alerts},
        )
    return "done"


async def _handle_weekly_reflection_prompt(db: Session, job: EngagementJob) -> str:
    from app.services import wellbeing as wb

    status = wb.get_reflection_status(db, job.tenant_id, job.member_id)
    if not status["due"]:
        return "skipped"  # answered since this was queued
    profile = wellbeing_service.get_profile(db, job.tenant_id, job.member_id)
    if not (profile and profile.profiling_consent_at):
        return "skipped"
    text = (
        "It's been a week - want to take a moment to reflect? Totally optional, answer whatever feels useful, or "
        "just say \"skip\" if you'd rather not this week.\n\n"
        "- What went well this week?\n- What did you find difficult?\n- What would you like to focus on next week?"
    )
    if not await post_assistant_message(db, job.tenant_id, job.member_id, text, kind="reflection"):
        return "skipped"
    if profile.reminders_consent_at:
        await _notify_member(db, job.tenant_id, job.member_id, "Afyaco", "You have a new message in your wellbeing chat.")
    return "done"


def _trained_since(db: Session, tenant_id: uuid.UUID, member_id: uuid.UUID, since: datetime) -> bool:
    from app.models.health_ai import HealthAIEntry

    return db.query(HealthAIEntry.id).filter(
        HealthAIEntry.tenant_id == tenant_id, HealthAIEntry.member_id == member_id,
        HealthAIEntry.kind == "workout", HealthAIEntry.created_at >= since,
    ).first() is not None


async def _handle_workout_reminder(db: Session, job: EngagementJob) -> str:
    """Nudges the member about the fitness plan they already built, with a
    button straight to the Live Form Coach. Self-terminating: if the plan is
    gone the job stops rescheduling itself, so deleting a plan needs no
    explicit cancellation."""
    plan = latest_fitness_plan(db, job.tenant_id, job.member_id)
    if plan is None:
        return "skipped"

    gap = _reminder_gap_days(plan)
    # Someone who is already training doesn't need telling to train. The next
    # reminder is still queued, so this stays a pause rather than a stop.
    if _trained_since(db, job.tenant_id, job.member_id, _now() - timedelta(days=gap)):
        schedule_workout_reminder(db, job.tenant_id, job.member_id)
        return "skipped"

    where = "gym" if plan.kind == "gym" else "home"
    days = plan.result.get("weekly_plan") or []
    first = (days[0] or {}).get("focus") if days else None
    text = (
        f"Your {where} plan - {plan.title} - is still waiting whenever you want it"
        + (f". Day 1 is {first}" if first else "")
        + ". Want to train today? The Live Form Coach can walk you through it, counting your reps and "
        "watching your form. No pressure if today isn't the day."
    )
    actions = [{"label": "Open Live Form Coach", "href": LIVE_COACH_LINK}]
    if not await post_assistant_message(db, job.tenant_id, job.member_id, text, kind="activity", actions=actions):
        return "skipped"  # no chat consent - nowhere to put it

    profile = wellbeing_service.get_profile(db, job.tenant_id, job.member_id)
    if profile and profile.reminders_consent_at:
        await _notify_member(db, job.tenant_id, job.member_id, "Afyaco", "You have a new message in your wellbeing chat.")
    schedule_workout_reminder(db, job.tenant_id, job.member_id)
    return "done"


HANDLERS = {
    "checkin_reminder": _handle_checkin_reminder,
    "workout_reminder": _handle_workout_reminder,
    "journey_step": _handle_journey_step,
    "challenge_checkin": _handle_challenge_checkin,
    "challenge_completed": _handle_challenge_completed,
    "challenge_day_logged": _handle_challenge_day_logged,
    "retention_sweep": _handle_retention_sweep,
    "crisis_unreviewed": _handle_crisis_unreviewed,
    "weekly_reflection_prompt": _handle_weekly_reflection_prompt,
    "support_escalation": _handle_support_escalation,
}


# ---- the runner ------------------------------------------------------------

def _claim(session_factory, limit: int) -> list[uuid.UUID]:
    """Atomically marks due jobs 'running' and returns their ids. SKIP LOCKED
    means concurrent workers never claim the same row."""
    db = session_factory()
    try:
        now = _now()
        # Recover jobs a crashed worker left 'running'.
        for stale in db.query(EngagementJob).filter(EngagementJob.status == "running", EngagementJob.updated_at < now - STALE_RUNNING).all():
            stale.status = "pending"
        db.flush()  # SessionLocal has autoflush off; the claim query below must see the recovery
        rows = (
            db.query(EngagementJob)
            .filter(EngagementJob.status == "pending", EngagementJob.run_at <= now)
            .order_by(EngagementJob.run_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .all()
        )
        for row in rows:
            row.status = "running"
            row.attempts += 1
        ids = [r.id for r in rows]
        db.commit()
        return ids
    finally:
        db.close()


async def _run_one(session_factory, job_id: uuid.UUID) -> str:
    db = session_factory()
    try:
        job = db.get(EngagementJob, job_id)
        handler = HANDLERS.get(job.kind)
        try:
            outcome = await handler(db, job) if handler else "skipped"
            job.status, job.executed_at, job.last_error = outcome, _now(), None
        except Exception as exc:
            db.rollback()
            job = db.get(EngagementJob, job_id)
            logger.exception("Engagement job %s (%s) failed", job_id, job.kind)
            job.last_error = f"{type(exc).__name__}: {exc}"[:300]
            if job.attempts >= MAX_ATTEMPTS:
                job.status = "failed"
            else:
                job.status = "pending"
                job.run_at = _now() + timedelta(minutes=5 * job.attempts)
            outcome = job.status
        db.commit()
        return outcome
    finally:
        db.close()


async def run_due_jobs(session_factory=SessionLocal, limit: int = 20) -> int:
    ids = _claim(session_factory, limit)
    for job_id in ids:
        await _run_one(session_factory, job_id)
    return len(ids)


async def run_engagement_loop() -> None:
    """Started once at app startup (see app/main.py), alongside the
    appointment-reminder loop. Safe with several workers (see _claim)."""
    while True:
        try:
            db = SessionLocal()
            try:
                schedule_retention_sweeps(db)
                schedule_unreviewed_crisis_alerts(db)
                schedule_weekly_reflection_prompts(db)
                db.commit()
            finally:
                db.close()
            await run_due_jobs()
        except Exception:
            logger.exception("Unexpected error in engagement loop.")
        await asyncio.sleep(POLL_SECONDS)
