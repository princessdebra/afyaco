import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import IdMixin, TimestampMixin

# Part D of the wellbeing content catalogue: who must sign off what.
REVIEW_AREAS = {
    "medical": "Medical practitioner",
    "psychology": "Clinical psychologist",
    "nutrition": "Registered nutritionist or dietitian",
    "exercise": "Qualified exercise professional or physiotherapist",
    "language": "Kiswahili language specialist",
    "safety": "Safety and accessibility review",
    "final": "Authorised content owner (final sign-off)",
}

# Part E: the decision a reviewer may record. Only "approve" counts towards
# publication; everything else holds the item back.
DECISIONS = {
    "approve": "Approve - suitable for publication",
    "amend": "Approve with amendments - suitable after specified changes",
    "reject": "Reject - not suitable for publication",
    "return": "Return for further review",
}

ITEM_TYPES = ("microstep", "challenge")


class ContentReview(IdMixin, TimestampMixin, Base):
    """One reviewer's decision on one item, in one review area, for one version
    of that item. Append-only: the latest row per (item, area) is what counts,
    and earlier rows stay as the audit trail of how an item was approved.
    """

    __tablename__ = "content_reviews"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    item_type: Mapped[str] = mapped_column(String(20), index=True)  # microstep | challenge
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    item_version: Mapped[int] = mapped_column(Integer)
    area: Mapped[str] = mapped_column(String(20))
    decision: Mapped[str] = mapped_column(String(20))
    comments: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewer_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    reviewer_name: Mapped[str] = mapped_column(String(160))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_review_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
