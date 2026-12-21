import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import IdMixin, TimestampMixin


class FulfilmentSenderRole(str, enum.Enum):
    MEMBER = "member"
    PROVIDER_STAFF = "provider_staff"  # pharmacy or laboratory staff


class FulfilmentMessage(IdMixin, TimestampMixin, Base):
    """A member asking a pharmacy/lab about their order's progress, and the
    reply — same shape as ChatMessage (app/models/chat.py), but scoped to a
    FulfilmentOrder instead of a Consultation, since pharmacy/lab contact
    isn't tied to a clinician appointment at all.
    """

    __tablename__ = "fulfilment_messages"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    fulfilment_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("fulfilment_orders.id"), index=True
    )
    sender_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    sender_role: Mapped[FulfilmentSenderRole] = mapped_column(Enum(FulfilmentSenderRole, name="fulfilment_sender_role"))
    body: Mapped[str] = mapped_column(Text)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
