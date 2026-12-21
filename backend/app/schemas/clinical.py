import uuid
from datetime import date, datetime

from pydantic import BaseModel

from app.models.clinical import AllergySeverity, ConditionStatus, DiagnosisStatus


class Icd11CodeOut(BaseModel):
    code: str
    title: str
    chapter: str
    definition: str | None = None

    class Config:
        from_attributes = True


class AllergyCreate(BaseModel):
    substance: str
    reaction: str | None = None
    severity: AllergySeverity = AllergySeverity.MILD


class AllergyOut(BaseModel):
    id: uuid.UUID
    substance: str
    reaction: str | None
    severity: AllergySeverity
    confirmed: bool

    class Config:
        from_attributes = True


class ConditionCreate(BaseModel):
    name: str
    status: ConditionStatus = ConditionStatus.ACTIVE


class ConditionOut(BaseModel):
    id: uuid.UUID
    name: str
    status: ConditionStatus

    class Config:
        from_attributes = True


class CurrentMedicationOut(BaseModel):
    id: uuid.UUID
    drug: str | None
    dose: str | None
    prescribed_by: str | None
    created_at: datetime


class ClinicalContextOut(BaseModel):
    member_id: uuid.UUID
    full_name: str
    date_of_birth: date | None
    sex: str | None = None
    patient_ref: str | None = None  # Member.external_ref — the tenant's own member/patient identifier
    allergies: list[AllergyOut]
    conditions: list[ConditionOut]
    current_medications: list[CurrentMedicationOut]


class DiagnosisCreate(BaseModel):
    consultation_id: uuid.UUID
    icd_code: str
    status: DiagnosisStatus = DiagnosisStatus.PROVISIONAL
    is_primary: bool = False
    clinical_rationale: str | None = None


class DiagnosisOut(BaseModel):
    id: uuid.UUID
    consultation_id: uuid.UUID
    icd_code: str
    icd_title: str
    status: DiagnosisStatus
    is_primary: bool
    clinical_rationale: str | None
    created_at: datetime

    class Config:
        from_attributes = True
