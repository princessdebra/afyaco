import enum
import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Enum, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import IdMixin, TimestampMixin


class UserRole(str, enum.Enum):
    """Mirrors the user table in brief §3."""

    MEMBER = "member"
    # Insurer-side ops staff — generic across every insurer tenant on this
    # platform (Jubilee, Old Mutual, Minet, etc.), never specific to one.
    INSURER_OPS = "insurer_ops"
    CLINICIAN = "clinician"
    PROVIDER_PARTICIPANT = "provider_participant"
    PHARMACY = "pharmacy"
    LABORATORY = "laboratory"
    CLAIMS_OFFICER = "claims_officer"
    TENANT_ADMIN = "tenant_admin"


class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "users"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    # Globally unique, not per-tenant — login resolves the tenant FROM the
    # email, the user never picks it themselves (one person, one employer/
    # insurer, one login identity).
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[UserRole] = mapped_column(Enum(UserRole, name="user_role"))
    full_name: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Set when role == MEMBER, links the login identity to the operational member record.
    member_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("members.id"), nullable=True
    )
    # Set when role in (CLINICIAN, PROVIDER_PARTICIPANT): this login IS/represents
    # that provider row, scoping which appointments/consultations they can see
    # and act on. Left null for INSURER_OPS/TENANT_ADMIN, who see across the tenant.
    provider_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("providers.id"), nullable=True
    )
    # Once-per-member consent to use the AI wellness chatbot (brief's consent
    # requirement) — set on first POST /wellness/consent, independent of the
    # per-conversation consent_captured_at on WellnessConversation.
    wellness_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Staff explicitly authorised to receive and read wellness crisis cases -
    # separate from ordinary insurance-admin roles. If a tenant has no
    # responders configured, crisis cases fall back to its TENANT_ADMINs so a
    # flag is never silently dropped.
    crisis_responder: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Wellbeing content-review areas this user may sign off (app/services/content_review.py).
    content_review_areas: Mapped[list | None] = mapped_column(JSON, nullable=True)
