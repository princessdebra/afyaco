import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import IdMixin, TimestampMixin


class WellnessConversationStatus(str, enum.Enum):
    ACTIVE = "active"
    CRISIS_FLAGGED = "crisis_flagged"
    CLOSED = "closed"


class WellnessConversation(IdMixin, TimestampMixin, Base):
    """One wellness-chatbot thread for a member. Consent is captured once per
    member (see User.wellness_consent_at) but recorded again per-conversation
    for the same auditability reason consultations record consent per visit.
    """

    __tablename__ = "wellness_conversations"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    status: Mapped[WellnessConversationStatus] = mapped_column(
        Enum(WellnessConversationStatus, name="wellness_conversation_status"),
        default=WellnessConversationStatus.ACTIVE,
    )
    consent_captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Separate threads so a weekly reflection or an activity check-in doesn't
    # interrupt whatever the member was discussing: general (their own
    # questions) | activity (microstep and challenge check-ins) | reflection
    # (the weekly one). One live thread per kind per member.
    kind: Mapped[str] = mapped_column(String(20), default="general", server_default="general", index=True)


class WellnessMessageRole(str, enum.Enum):
    MEMBER = "member"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class WellnessMessage(IdMixin, TimestampMixin, Base):
    __tablename__ = "wellness_messages"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wellness_conversations.id"), index=True
    )
    role: Mapped[WellnessMessageRole] = mapped_column(Enum(WellnessMessageRole, name="wellness_message_role"))
    content: Mapped[str] = mapped_column(Text)
    # Tool calls the assistant made (and their results) for this turn, if
    # any — kept for audit/debugging, never required to render the message.
    tool_calls: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Optional buttons rendered under the message: [{"label": ..., "href": ...}].
    # Used by proactive messages that are asking the member to go somewhere —
    # a workout reminder pointing at the Live Form Coach, say. Always
    # server-generated; hrefs are in-app paths, never arbitrary URLs.
    actions: Mapped[list | None] = mapped_column(JSON, nullable=True)


class WellnessDocCategory(str, enum.Enum):
    PLATFORM_HELP = "platform_help"
    WELLNESS_GENERAL = "wellness_general"


class WellnessDoc(IdMixin, TimestampMixin, Base):
    """FAQ/platform-help corpus for app.services.wellness_rag — small enough
    (realistically a few hundred rows) that embeddings are stored as a plain
    JSON float array and matched by cosine similarity in Python rather than
    adding a vector-store dependency to this stack (see docs/wellness-chatbot.md).
    """

    __tablename__ = "wellness_docs"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text)
    category: Mapped[WellnessDocCategory] = mapped_column(Enum(WellnessDocCategory, name="wellness_doc_category"))
    embedding: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)


class CrisisFlag(IdMixin, TimestampMixin, Base):
    """Durable, queryable record that a conversation was flagged as a
    possible mental-health crisis — separate from the ephemeral Notification
    push, same split already used for allergy-override auditing. Always
    written server-side regardless of how the model's reply was phrased.
    """

    __tablename__ = "crisis_flags"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wellness_conversations.id"), index=True
    )
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    reason: Mapped[str] = mapped_column(Text)
    flagged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Retention (see app/services/retention.py). A legal hold stops the transcript being purged.
    # How many 'still unreviewed' alerts have been sent for this flag (see services/engagement.py).
    unreviewed_alerts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    transcript_purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    legal_hold: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    legal_hold_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
