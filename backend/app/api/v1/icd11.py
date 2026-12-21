import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_db_user, get_current_user, require_roles
from app.models.clinical import Diagnosis, Icd11Code
from app.models.user import User, UserRole
from app.schemas.clinical import DiagnosisCreate, DiagnosisOut, Icd11CodeOut
from app.services import audit
from app.services import chat as chat_service

router = APIRouter(tags=["clinical"])

CLINICIAN_ROLES = (UserRole.CLINICIAN, UserRole.PROVIDER_PARTICIPANT)


@router.get("/icd11", response_model=list[Icd11CodeOut])
def search_icd11(
    search: str = "",
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Icd11Code]:
    """Searches the real WHO ICD-11 MMS linearization, crawled from a
    self-hosted WHO ICD-API container (see scripts/seed_icd11.py).
    """
    query = db.query(Icd11Code)
    if search:
        like = f"%{search.lower()}%"
        query = query.filter(
            (Icd11Code.title.ilike(like)) | (Icd11Code.code.ilike(like))
        )
    return query.order_by(Icd11Code.title).limit(25).all()


@router.post("/diagnoses", response_model=DiagnosisOut, status_code=status.HTTP_201_CREATED)
def create_diagnosis(
    payload: DiagnosisCreate,
    current: CurrentUser = Depends(require_roles(*CLINICIAN_ROLES)),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> Diagnosis:
    _, appointment = chat_service.authorize_consultation_access(
        db, tenant_id=current.tenant_id, user=user, role=current.role, consultation_id=payload.consultation_id
    )
    # code is no longer the primary key (release-scoped, see the model) —
    # look it up by the code value itself, newest release first.
    icd = (
        db.query(Icd11Code)
        .filter(Icd11Code.code == payload.icd_code)
        .order_by(Icd11Code.release.desc())
        .first()
    )
    if icd is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown ICD-11 code")

    diagnosis = Diagnosis(
        tenant_id=current.tenant_id,
        consultation_id=payload.consultation_id,
        member_id=appointment.member_id,
        icd_code=icd.code,
        icd_title=icd.title,
        status=payload.status,
        is_primary=payload.is_primary,
        clinical_rationale=payload.clinical_rationale,
        diagnosed_by_user_id=current.user_id,
    )
    db.add(diagnosis)
    db.flush()

    audit.record(
        db, tenant_id=current.tenant_id, actor_user_id=current.user_id,
        action="diagnosis.created", resource_type="diagnosis", resource_id=str(diagnosis.id),
        context={"icd_code": icd.code},
    )
    db.commit()
    db.refresh(diagnosis)
    return diagnosis


@router.get("/diagnoses", response_model=list[DiagnosisOut])
def list_diagnoses(
    member_id: uuid.UUID,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Diagnosis]:
    return (
        db.query(Diagnosis)
        .filter(Diagnosis.tenant_id == current.tenant_id, Diagnosis.member_id == member_id)
        .order_by(Diagnosis.created_at.desc())
        .all()
    )
