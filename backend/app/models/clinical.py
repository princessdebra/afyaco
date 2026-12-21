import enum
import uuid

from sqlalchemy import Boolean, Enum, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import IdMixin, TimestampMixin


class AllergySeverity(str, enum.Enum):
    MILD = "mild"
    MODERATE = "moderate"
    SEVERE = "severe"


class MemberAllergy(IdMixin, TimestampMixin, Base):
    """Member-reported (or clinician-confirmed) allergy — the whole point is
    for a prescribing clinician to see this before ordering, not a complete
    allergy/intolerance registry.
    """

    __tablename__ = "member_allergies"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    substance: Mapped[str] = mapped_column(String(255))
    reaction: Mapped[str | None] = mapped_column(String(255), nullable=True)
    severity: Mapped[AllergySeverity] = mapped_column(Enum(AllergySeverity, name="allergy_severity"), default=AllergySeverity.MILD)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)  # vs member-reported/unverified


class ConditionStatus(str, enum.Enum):
    ACTIVE = "active"
    RESOLVED = "resolved"


class MemberCondition(IdMixin, TimestampMixin, Base):
    """Member-reported ongoing or past condition — distinct from the
    per-consultation Diagnosis below: this is the longitudinal problem list,
    that's what the clinician assessed in one encounter."""

    __tablename__ = "member_conditions"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    status: Mapped[ConditionStatus] = mapped_column(Enum(ConditionStatus, name="condition_status"), default=ConditionStatus.ACTIVE)


class Icd11Code(IdMixin, TimestampMixin, Base):
    """The real WHO ICD-11 MMS linearization, crawled from a self-hosted
    WHO ICD-API Docker container (scripts/seed_icd11.py) — not sample data.
    `entity_uri`/`parent_uri` preserve the actual WHO hierarchy; `release`
    is the linearization release id (e.g. "2026-01") the row came from, so
    re-crawling a newer release never collides with an older one.
    """

    __tablename__ = "icd11_codes"
    __table_args__ = (UniqueConstraint('code', 'release', name='uq_icd11_code_release'),)

    code: Mapped[str] = mapped_column(String(16), index=True)
    release: Mapped[str] = mapped_column(String(16), index=True)
    title: Mapped[str] = mapped_column(String(500))
    definition: Mapped[str | None] = mapped_column(Text, nullable=True)
    chapter: Mapped[str] = mapped_column(String(255))
    class_kind: Mapped[str] = mapped_column(String(32))
    entity_uri: Mapped[str] = mapped_column(String(500), unique=True, index=True)
    parent_uri: Mapped[str | None] = mapped_column(String(500), nullable=True)


class DiagnosisStatus(str, enum.Enum):
    CONFIRMED = "confirmed"
    PROVISIONAL = "provisional"
    DIFFERENTIAL = "differential"
    RULED_OUT = "ruled_out"


class Diagnosis(IdMixin, TimestampMixin, Base):
    """One encounter's diagnosis entry — the ENCOUNTER record, not the
    longitudinal problem list (MemberCondition above). A clinician may later
    choose to reflect a diagnosis onto the problem list, but that's a
    separate, explicit action, never automatic.
    """

    __tablename__ = "diagnoses"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    consultation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("consultations.id"), index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("members.id"), index=True)
    icd_code: Mapped[str] = mapped_column(String(16))
    icd_title: Mapped[str] = mapped_column(String(255))  # denormalized at creation time
    status: Mapped[DiagnosisStatus] = mapped_column(Enum(DiagnosisStatus, name="diagnosis_status"), default=DiagnosisStatus.PROVISIONAL)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    clinical_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    diagnosed_by_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))


class UploadedFile(IdMixin, TimestampMixin, Base):
    """A member-uploaded document (e.g. a paper prescription from a doctor
    outside this system) — bytes live on the uploads volume, never served as
    a public static path; only a dedicated authenticated endpoint streams
    them back to the owner.
    """

    __tablename__ = "uploaded_files"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id"), index=True)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), index=True)
    content_type: Mapped[str] = mapped_column(String(128))
    byte_size: Mapped[int] = mapped_column(Integer)
    disk_path: Mapped[str] = mapped_column(String(512))
    original_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
