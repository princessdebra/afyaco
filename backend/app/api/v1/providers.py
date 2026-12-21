import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_db_user, get_current_user, require_roles
from app.models.appointment import Appointment
from app.models.provider import Provider, ProviderType
from app.models.user import User, UserRole
from app.schemas.provider import ProviderOut

router = APIRouter(prefix="/providers", tags=["providers"])

PROVIDER_STAFF_ROLES = (UserRole.CLINICIAN, UserRole.PROVIDER_PARTICIPANT)


class StatusUpdate(BaseModel):
    status: str  # "available" | "unavailable"


@router.get("", response_model=list[ProviderOut])
def list_providers(
    type: ProviderType | None = None,
    specialty: str | None = None,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Provider]:
    """Digitised panel data (brief §2) — this is the platform's own cache, not a
    live adapter call, since provider search doesn't carry the same
    consequential-decision risk as eligibility/benefits (brief §5).
    """
    query = db.query(Provider).filter(Provider.tenant_id == current.tenant_id, Provider.is_active.is_(True))
    if type is not None:
        query = query.filter(Provider.type == type)
    if specialty:
        query = query.filter(Provider.specialties.any(specialty))
    return query.order_by(Provider.name).all()


@router.get("/eligible", response_model=list[ProviderOut])
def list_eligible_doctors(
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> list[Provider]:
    """Doctors the member can call/chat with right now — on their panel
    (same tenant) AND they've had at least one appointment together before.
    Calling a doctor you've never seen isn't a "call a doctor you know"
    action, it's Find Care's job.
    """
    if user.member_id is None:
        return []
    provider_ids = (
        db.query(Appointment.provider_id)
        .filter(Appointment.tenant_id == current.tenant_id, Appointment.member_id == user.member_id)
        .distinct()
    )
    return (
        db.query(Provider)
        .filter(Provider.tenant_id == current.tenant_id, Provider.is_active.is_(True), Provider.id.in_(provider_ids))
        .order_by(Provider.name)
        .all()
    )


@router.get("/me", response_model=ProviderOut)
def get_my_provider(
    current: CurrentUser = Depends(require_roles(*PROVIDER_STAFF_ROLES)),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> Provider:
    provider = db.query(Provider).filter(Provider.id == user.provider_id, Provider.tenant_id == current.tenant_id).first()
    if provider is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No provider linked to this account")
    return provider


@router.patch("/me/status", response_model=ProviderOut)
def set_my_status(
    payload: StatusUpdate,
    current: CurrentUser = Depends(require_roles(*PROVIDER_STAFF_ROLES)),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> Provider:
    if payload.status not in ("available", "unavailable"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "status must be 'available' or 'unavailable'")
    provider = db.query(Provider).filter(Provider.id == user.provider_id, Provider.tenant_id == current.tenant_id).first()
    if provider is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No provider linked to this account")
    provider.availability_status = payload.status
    db.commit()
    db.refresh(provider)
    return provider


@router.get("/{provider_id}", response_model=ProviderOut)
def get_provider(
    provider_id: uuid.UUID,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Provider:
    return db.query(Provider).filter(Provider.id == provider_id, Provider.tenant_id == current.tenant_id).first()
