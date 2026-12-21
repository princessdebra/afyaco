import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import IdMixin, TimestampMixin

# Statuses are plain strings validated in app/services/wellbeing.py rather than
# Postgres enums — adding a state later is then a code change, not an
# ALTER TYPE migration.

GOAL_AREAS = (
    "sleep", "stress", "physical_activity", "nutrition", "mental_wellbeing",
    "condition_management", "general_wellbeing",
    # Added with the wellbeing content catalogue (app/data/wellbeing_catalogue.py).
    "hydration", "social_wellbeing", "workplace_wellbeing",
)


class MemberWellbeingProfile(IdMixin, TimestampMixin, Base):
    """Structured, member-editable, consent-gated personalisation profile.
    Separate from conversation history and from the chatbot-use consent
    (User.wellness_consent_at): profiling_consent_at is its own purpose."""

    __tablename__ = "member_wellbeing_profiles"
    __table_args__ = (UniqueConstraint("tenant_id", "member_id", name="uq_wellbeing_profile_member"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    profiling_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    preferred_language: Mapped[str | None] = mapped_column(String(20), nullable=True)  # 'en' | 'sw'
    communication_preference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    preferred_activities: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Proactive reminders are their own consent: null = off. Hour is East Africa Time.
    reminders_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reminder_hour: Mapped[int] = mapped_column(Integer, default=8, server_default="8")


class WellbeingGoal(IdMixin, TimestampMixin, Base):
    __tablename__ = "wellbeing_goals"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    area: Mapped[str] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | achieved | dropped


class WellbeingCheckIn(IdMixin, TimestampMixin, Base):
    """Self-reported 1-5 scales. Not a clinical assessment and never
    presented or interpreted as one."""

    __tablename__ = "wellbeing_checkins"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    mood: Mapped[int] = mapped_column(Integer)
    energy: Mapped[int] = mapped_column(Integer)
    sleep: Mapped[int] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)


class WellbeingIntervention(IdMixin, TimestampMixin, Base):
    """The approved-microsteps catalogue. The assistant may only offer rows
    whose approval_status is 'approved' — 'draft' rows are never offered."""

    __tablename__ = "wellbeing_interventions"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_wellbeing_intervention_code"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(60))
    category: Mapped[str] = mapped_column(String(40))  # one of GOAL_AREAS
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=5)  # for ordering only
    duration_label: Mapped[str | None] = mapped_column(String(40), nullable=True)  # what the member is shown
    difficulty: Mapped[str] = mapped_column(String(20), default="easy")
    language: Mapped[str] = mapped_column(String(10), default="en")
    follow_up_question: Mapped[str | None] = mapped_column(String(255), nullable=True)
    safety_notes: Mapped[list | None] = mapped_column(JSON, nullable=True)
    approval_status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved | retired
    reviewed_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Review areas that must all approve THIS version before it can be published.
    required_reviews: Mapped[list | None] = mapped_column(JSON, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    next_review_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MemberIntervention(IdMixin, TimestampMixin, Base):
    """One microstep offered to one member, and how it went."""

    __tablename__ = "member_interventions"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    intervention_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("wellbeing_interventions.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="suggested")  # suggested | tried | skipped
    helpful: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # The 4-option reflection: helped | neutral | not_helpful | unsure. `helpful`
    # above is kept in sync (derived) for the older boolean-based ranking code;
    # this is the richer signal new code should read.
    feedback_rating: Mapped[str | None] = mapped_column(String(20), nullable=True)
    feedback: Mapped[str | None] = mapped_column(String(500), nullable=True)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HumanSupportRequest(IdMixin, TimestampMixin, Base):
    """A real hand-off to a person, with an owner and a response deadline.
    Deliberately carries no transcript — staff see the reason the member gave."""

    __tablename__ = "human_support_requests"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("wellness_conversations.id"), nullable=True)
    urgency: Mapped[str] = mapped_column(String(20), default="routine")  # routine | urgent
    reason: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | accepted | resolved
    due_by: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WellbeingJourney(IdMixin, TimestampMixin, Base):
    """A member-started guided programme (see app/services/journeys.py).
    Day content is generated deterministically from the approved microsteps
    and the member's own recorded data - never by the model."""

    __tablename__ = "wellbeing_journeys"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | completed | stopped
    start_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # midnight East Africa Time of day 1


class EngagementJob(IdMixin, TimestampMixin, Base):
    """Durable scheduled work, claimed with FOR UPDATE SKIP LOCKED so two
    workers can never run the same job. dedupe_key makes scheduling
    idempotent."""

    __tablename__ = "engagement_jobs"
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_engagement_job_dedupe"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(40))  # checkin_reminder | journey_step | support_escalation
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending | done | skipped | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(160))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)


class WellbeingChallenge(IdMixin, TimestampMixin, Base):
    """Catalogue of challenges. Like microsteps, only approval_status =
    'approved' rows are ever listed or joinable - seeded rows start as draft."""

    __tablename__ = "wellbeing_challenges"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_wellbeing_challenge_code"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text)
    intro: Mapped[str | None] = mapped_column(Text, nullable=True)  # member-facing introduction
    # One entry per day: {"day": 1, "activity": "...", "microstep": "MS002"|null}
    daily_plan: Mapped[list | None] = mapped_column(JSON, nullable=True)
    difficulty: Mapped[str | None] = mapped_column(String(20), nullable=True)
    badge: Mapped[str | None] = mapped_column(String(80), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    area: Mapped[str] = mapped_column(String(40))
    tracking: Mapped[str] = mapped_column(String(20))  # self_report (member says they did it) | checkin (a saved check-in counts)
    duration_days: Mapped[int] = mapped_column(Integer)
    target_days: Mapped[int] = mapped_column(Integer)  # days that must be logged within the window
    safety_notes: Mapped[list | None] = mapped_column(JSON, nullable=True)
    approval_status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved | retired
    reviewed_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    required_reviews: Mapped[list | None] = mapped_column(JSON, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    next_review_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MemberChallenge(IdMixin, TimestampMixin, Base):
    __tablename__ = "member_challenges"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    challenge_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("wellbeing_challenges.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | paused | completed | ended | left
    start_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # midnight EAT of day 1
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Set while paused; on resume, start_date is shifted forward by the paused
    # duration so the window (and "day X of Y") picks up where it left off
    # rather than the pause counting against the member.
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MemberChallengeLog(IdMixin, TimestampMixin, Base):
    """One row per challenge per calendar day (EAT): a day can only count once."""

    __tablename__ = "member_challenge_logs"
    __table_args__ = (UniqueConstraint("member_challenge_id", "day", name="uq_challenge_log_day"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_challenge_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("member_challenges.id"), index=True)
    day: Mapped[str] = mapped_column(String(10))  # ISO date, East Africa Time
    source: Mapped[str] = mapped_column(String(20))  # self_report | checkin


class PointsLedger(IdMixin, TimestampMixin, Base):
    """Append-only, non-monetary points. dedupe_key makes every award
    idempotent, so retries and double-taps can never double-count."""

    __tablename__ = "points_ledger"
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_points_dedupe"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    points: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(40))
    dedupe_key: Mapped[str] = mapped_column(String(160))


class MicrostepIntention(IdMixin, TimestampMixin, Base):
    """A member's own stated plan for a microstep - an implementation
    intention ("after lunch, Mon/Wed/Fri"), never automation. Nothing reads
    this to auto-mark anything complete; it exists purely so the member (and,
    if they ask, the chatbot) can see what they meant to do. One per
    (member, microstep) - setting a new one replaces the old."""

    __tablename__ = "microstep_intentions"
    __table_args__ = (UniqueConstraint("tenant_id", "member_id", "intervention_id", name="uq_intention_member_step"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    intervention_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("wellbeing_interventions.id"), index=True)
    frequency: Mapped[str] = mapped_column(String(120))  # member's own words, e.g. "Mon, Wed, Fri"
    preferred_time: Mapped[str | None] = mapped_column(String(80), nullable=True)  # e.g. "After lunch"
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | archived


class WeeklyReflection(IdMixin, TimestampMixin, Base):
    """One optional reflection per member per ISO week (East Africa Time).
    Every field is optional - a member can submit with some or all blank."""

    __tablename__ = "weekly_reflections"
    __table_args__ = (UniqueConstraint("tenant_id", "member_id", "week_start", name="uq_reflection_member_week"),)

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    week_start: Mapped[str] = mapped_column(String(10))  # ISO date (Monday), East Africa Time
    went_well: Mapped[str | None] = mapped_column(String(600), nullable=True)
    found_difficult: Mapped[str | None] = mapped_column(String(600), nullable=True)
    focus_next: Mapped[str | None] = mapped_column(String(600), nullable=True)
    skipped: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
