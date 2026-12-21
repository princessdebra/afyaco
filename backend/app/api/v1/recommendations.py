import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_db_user, get_current_user, require_roles
from app.models.clinical import UploadedFile
from app.models.consultation import ClinicalRecommendation, RecommendationKind
from app.models.fulfilment import FulfilmentKind, FulfilmentOrder, FulfilmentStatus
from app.models.provider import Provider, ProviderType
from app.models.user import User, UserRole
from app.schemas.recommendation import FulfilmentOut, RecommendationOut
from app.services import audit
from app.services import chat as chat_service

router = APIRouter(prefix="/recommendations", tags=["recommendations"])

CLINICIAN_ROLES = (UserRole.CLINICIAN, UserRole.PROVIDER_PARTICIPANT)


class LabOrderCreate(BaseModel):
    member_id: uuid.UUID
    provider_id: uuid.UUID
    test_name: str


class PrescriptionCreate(BaseModel):
    consultation_id: uuid.UUID
    drug_name: str
    # `dosage` is the composed human-readable summary (e.g. "500mg tablet,
    # 1 tab PO 3x daily for 7 days") — the frontend builds this from the
    # structured fields below before sending, so every existing consumer of
    # details["dose"] keeps working unchanged. The structured fields are
    # stored alongside it for anything that wants the actual breakdown later.
    dosage: str
    strength: str | None = None
    dosage_form: str | None = None  # tablet, capsule, syrup, injection, ...
    route: str | None = None  # oral, topical, IV, IM, ...
    frequency: str | None = None
    duration: str | None = None
    quantity: str | None = None
    refills: int | None = None
    instructions: str | None = None
    # First-class, auditable override — separate from `instructions` so it's
    # a real queryable field (and a dedicated audit.record() entry below),
    # not a bracketed note buried in free text the clinician typed.
    allergy_override_substance: str | None = None
    allergy_override_reason: str | None = None


class ClinicianLabOrderCreate(BaseModel):
    consultation_id: uuid.UUID
    test_name: str
    collection_method: str | None = None  # "physical" | "home_pickup" | None (member chooses later)
    clinical_indication: str | None = None
    priority: str | None = None  # routine | urgent | immediate
    specimen_type: str | None = None
    patient_prep: str | None = None
    result_routing_note: str | None = None


class FulfilCreate(BaseModel):
    provider_id: uuid.UUID
    collection_method: str | None = None
    delivery_address: str | None = None


class ExternalPrescriptionCreate(BaseModel):
    # Members aren't medics — the photo/PDF is the primary thing, typing the
    # drug name/dosage is an optional extra, not a requirement. At least one
    # of file_id or drug_name must be given (checked in the handler).
    drug_name: str | None = None
    dosage: str | None = None
    prescribed_by: str | None = None
    file_id: uuid.UUID | None = None


@router.get("", response_model=list[RecommendationOut])
def list_recommendations(
    member_id: uuid.UUID,
    kind: RecommendationKind | None = None,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RecommendationOut]:
    """Backs the Prescriptions and Lab Tests pages — a clinician's structured
    recommendation (brief §6 step 6) joined with its fulfilment workflow state
    (brief §9/§10), if one has been placed.
    """
    query = db.query(ClinicalRecommendation).filter(
        ClinicalRecommendation.tenant_id == current.tenant_id,
        ClinicalRecommendation.member_id == member_id,
    )
    if kind is not None:
        query = query.filter(ClinicalRecommendation.kind == kind)
    recs = query.order_by(ClinicalRecommendation.created_at.desc()).all()

    rec_ids = [r.id for r in recs]
    orders = (
        db.query(FulfilmentOrder)
        .filter(FulfilmentOrder.recommendation_id.in_(rec_ids))
        .all()
        if rec_ids
        else []
    )
    orders_by_rec = {o.recommendation_id: o for o in orders}
    provider_ids = {o.provider_id for o in orders}
    providers_by_id = {
        p.id: p for p in (db.query(Provider).filter(Provider.id.in_(provider_ids)).all() if provider_ids else [])
    }

    out = []
    for r in recs:
        order = orders_by_rec.get(r.id)
        fulfilment = None
        if order is not None:
            provider = providers_by_id.get(order.provider_id)
            fulfilment = FulfilmentOut(
                order_id=order.id,
                status=order.status,
                provider_name=provider.name if provider else None,
                provider_location=provider.location if provider else None,
                external_order_id=order.external_order_id,
                result_ref=order.result_ref,
                fulfilled_at=order.fulfilled_at,
                delivery_address=order.delivery_address,
            )
        out.append(
            RecommendationOut(
                id=r.id,
                kind=r.kind,
                details=r.details,
                requires_preauth=r.requires_preauth,
                created_at=r.created_at,
                fulfilment=fulfilment,
            )
        )
    return out


@router.post("/lab-order", response_model=RecommendationOut, status_code=status.HTTP_201_CREATED)
def create_lab_order(
    payload: LabOrderCreate,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecommendationOut:
    """Member self-service lab test booking (no prior consultation) — the
    "Book a Lab Test" action. `consultation_id` is null: this isn't a
    clinician's recommendation (brief §6 step 6), it's the member ordering a
    test directly, same as walking into a lab and asking for one.
    """
    provider = db.query(Provider).filter(
        Provider.id == payload.provider_id, Provider.tenant_id == current.tenant_id
    ).first()
    if provider is None or provider.type != ProviderType.LABORATORY:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Laboratory provider not found")

    recommendation = ClinicalRecommendation(
        tenant_id=current.tenant_id,
        consultation_id=None,
        member_id=payload.member_id,
        kind=RecommendationKind.LAB_TEST,
        # "test"/"type" (not test_name) — matches toUiLabTest's mapper and
        # every seeded lab row; this was previously a key mismatch that left
        # self-requested lab names blank in the UI.
        details={"ref": f"LAB-{uuid.uuid4().hex[:8].upper()}", "test": payload.test_name, "type": "Self-requested", "self_requested": True},
    )
    db.add(recommendation)
    db.flush()

    order = FulfilmentOrder(
        tenant_id=current.tenant_id,
        member_id=payload.member_id,
        recommendation_id=recommendation.id,
        provider_id=provider.id,
        kind=FulfilmentKind.LABORATORY,
        status=FulfilmentStatus.PLACED,
    )
    db.add(order)
    db.flush()

    audit.record(
        db,
        tenant_id=current.tenant_id,
        actor_user_id=current.user_id,
        action="lab_order.placed",
        resource_type="fulfilment_order",
        resource_id=str(order.id),
        context={"test_name": payload.test_name, "provider_id": str(provider.id)},
    )
    db.commit()

    return RecommendationOut(
        id=recommendation.id,
        kind=recommendation.kind,
        details=recommendation.details,
        requires_preauth=recommendation.requires_preauth,
        created_at=recommendation.created_at,
        fulfilment=FulfilmentOut(
            order_id=order.id,
            status=order.status,
            provider_name=provider.name,
            provider_location=provider.location,
            external_order_id=order.external_order_id,
            result_ref=order.result_ref,
            fulfilled_at=order.fulfilled_at,
            delivery_address=order.delivery_address,
        ),
    )


@router.post("/{recommendation_id}/refill", response_model=RecommendationOut, status_code=status.HTTP_201_CREATED)
def refill_prescription(
    recommendation_id: uuid.UUID,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecommendationOut:
    """"Request Refill" — places a new pharmacy fulfilment order against an
    existing prescription recommendation, reusing whichever provider last
    dispensed it (or any pharmacy on file if this is the first fulfilment).
    """
    recommendation = db.query(ClinicalRecommendation).filter(
        ClinicalRecommendation.id == recommendation_id,
        ClinicalRecommendation.tenant_id == current.tenant_id,
    ).first()
    if recommendation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prescription not found")
    if recommendation.kind != RecommendationKind.PRESCRIPTION:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only prescriptions can be refilled")

    previous_order = (
        db.query(FulfilmentOrder)
        .filter(FulfilmentOrder.recommendation_id == recommendation.id)
        .order_by(FulfilmentOrder.created_at.desc())
        .first()
    )
    provider = db.get(Provider, previous_order.provider_id) if previous_order else None
    if provider is None:
        provider = db.query(Provider).filter(
            Provider.tenant_id == current.tenant_id, Provider.type == ProviderType.PHARMACY
        ).first()
    if provider is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "No pharmacy available to fulfil this refill")

    order = FulfilmentOrder(
        tenant_id=current.tenant_id,
        member_id=recommendation.member_id,
        recommendation_id=recommendation.id,
        provider_id=provider.id,
        kind=FulfilmentKind.PHARMACY,
        status=FulfilmentStatus.PLACED,
    )
    db.add(order)
    db.flush()

    audit.record(
        db,
        tenant_id=current.tenant_id,
        actor_user_id=current.user_id,
        action="prescription.refill_requested",
        resource_type="fulfilment_order",
        resource_id=str(order.id),
    )
    db.commit()

    return RecommendationOut(
        id=recommendation.id,
        kind=recommendation.kind,
        details=recommendation.details,
        requires_preauth=recommendation.requires_preauth,
        created_at=recommendation.created_at,
        fulfilment=FulfilmentOut(
            order_id=order.id,
            status=order.status,
            provider_name=provider.name,
            provider_location=provider.location,
            external_order_id=order.external_order_id,
            result_ref=order.result_ref,
            fulfilled_at=order.fulfilled_at,
            delivery_address=order.delivery_address,
        ),
    )


@router.post("/prescription", response_model=RecommendationOut, status_code=status.HTTP_201_CREATED)
def create_prescription(
    payload: PrescriptionCreate,
    current: CurrentUser = Depends(require_roles(*CLINICIAN_ROLES)),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> RecommendationOut:
    """A clinician generating a prescription mid-call/chat — lands straight
    in the member's Prescriptions tab, same as a self-requested refill does.
    """
    _, appointment = chat_service.authorize_consultation_access(
        db, tenant_id=current.tenant_id, user=user, role=current.role, consultation_id=payload.consultation_id
    )

    recommendation = ClinicalRecommendation(
        tenant_id=current.tenant_id,
        consultation_id=payload.consultation_id,
        member_id=appointment.member_id,
        kind=RecommendationKind.PRESCRIPTION,
        details={
            # Matches the field names every other prescription row in the
            # system uses (see scripts/seed.py) — the Prescriptions page's
            # mapper (api/recommendations.js toUiPrescription) reads these
            # exact keys, not drug_name/dosage.
            "ref": f"RX-{uuid.uuid4().hex[:8].upper()}",
            "drug": payload.drug_name,
            "dose": payload.dosage,
            "by": user.full_name,
            "instructions": payload.instructions,
            "quantity": payload.quantity,
            # Structured breakdown, kept alongside the composed "dose" summary
            # above — not read by the current UI, but preserved for later use
            # (e.g. a real pharmacy integration) instead of discarded.
            "strength": payload.strength,
            "dosage_form": payload.dosage_form,
            "route": payload.route,
            "frequency": payload.frequency,
            "duration": payload.duration,
            "refills": payload.refills,
            # First-class fields, not folded into "instructions" — a real
            # query like "every prescription with an allergy override this
            # month" just filters on details->>'allergy_override_reason'
            # being non-null, instead of parsing free text.
            "allergy_override_substance": payload.allergy_override_substance,
            "allergy_override_reason": payload.allergy_override_reason,
        },
    )
    db.add(recommendation)
    db.flush()

    audit.record(
        db,
        tenant_id=current.tenant_id,
        actor_user_id=current.user_id,
        action="prescription.created",
        resource_type="clinical_recommendation",
        resource_id=str(recommendation.id),
        context={"drug_name": payload.drug_name},
    )
    # Separate, dedicated audit entry when this was an allergy override —
    # its own action name makes it directly queryable in audit_log without
    # needing to inspect every prescription.created row's context.
    if payload.allergy_override_reason:
        audit.record(
            db,
            tenant_id=current.tenant_id,
            actor_user_id=current.user_id,
            action="prescription.allergy_override",
            resource_type="clinical_recommendation",
            resource_id=str(recommendation.id),
            context={
                "drug_name": payload.drug_name,
                "allergy_substance": payload.allergy_override_substance,
                "reason": payload.allergy_override_reason,
            },
        )
    db.commit()

    return RecommendationOut(
        id=recommendation.id,
        kind=recommendation.kind,
        details=recommendation.details,
        requires_preauth=recommendation.requires_preauth,
        created_at=recommendation.created_at,
        fulfilment=None,
    )


@router.post("/lab-order/clinician", response_model=RecommendationOut, status_code=status.HTTP_201_CREATED)
def create_clinician_lab_order(
    payload: ClinicianLabOrderCreate,
    current: CurrentUser = Depends(require_roles(*CLINICIAN_ROLES)),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> RecommendationOut:
    """A clinician requesting a lab sample mid-call/chat — lands in the
    member's Lab Tests tab, where they still choose physical vs home pickup
    (and which lab) if the clinician didn't already pick a lab for them.
    """
    _, appointment = chat_service.authorize_consultation_access(
        db, tenant_id=current.tenant_id, user=user, role=current.role, consultation_id=payload.consultation_id
    )
    if payload.collection_method not in (None, "physical", "home_pickup"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "collection_method must be 'physical' or 'home_pickup'")

    recommendation = ClinicalRecommendation(
        tenant_id=current.tenant_id,
        consultation_id=payload.consultation_id,
        member_id=appointment.member_id,
        kind=RecommendationKind.LAB_TEST,
        details={
            # Same field-name note as create_prescription above — "test"/"type"
            # are what toUiLabTest actually reads.
            "ref": f"LAB-{uuid.uuid4().hex[:8].upper()}",
            "test": payload.test_name,
            "type": payload.priority.capitalize() if payload.priority else "Clinician requested",
            "by": user.full_name,
            "collection_method": payload.collection_method,
            "clinician_requested": True,
            "clinical_indication": payload.clinical_indication,
            "priority": payload.priority,
            "specimen_type": payload.specimen_type,
            "patient_prep": payload.patient_prep,
            "result_routing_note": payload.result_routing_note,
        },
    )
    db.add(recommendation)
    db.flush()

    audit.record(
        db,
        tenant_id=current.tenant_id,
        actor_user_id=current.user_id,
        action="lab_order.clinician_requested",
        resource_type="clinical_recommendation",
        resource_id=str(recommendation.id),
        context={"test_name": payload.test_name},
    )
    db.commit()

    return RecommendationOut(
        id=recommendation.id,
        kind=recommendation.kind,
        details=recommendation.details,
        requires_preauth=recommendation.requires_preauth,
        created_at=recommendation.created_at,
        fulfilment=None,
    )


@router.post("/{recommendation_id}/fulfil", response_model=RecommendationOut, status_code=status.HTTP_201_CREATED)
def fulfil_recommendation(
    recommendation_id: uuid.UUID,
    payload: FulfilCreate,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> RecommendationOut:
    """Member picking a pharmacy for a new prescription, or a lab (+ pickup
    vs physical visit) for a new lab order — the first fulfilment choice,
    as opposed to /refill which reuses whichever pharmacy was used last.
    """
    recommendation = db.query(ClinicalRecommendation).filter(
        ClinicalRecommendation.id == recommendation_id,
        ClinicalRecommendation.tenant_id == current.tenant_id,
    ).first()
    if recommendation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recommendation not found")
    if user.member_id is None or recommendation.member_id != user.member_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not your recommendation")

    expected_type = ProviderType.PHARMACY if recommendation.kind == RecommendationKind.PRESCRIPTION else ProviderType.LABORATORY
    provider = db.query(Provider).filter(
        Provider.id == payload.provider_id, Provider.tenant_id == current.tenant_id
    ).first()
    if provider is None or provider.type != expected_type:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{expected_type.value.capitalize()} provider not found")
    if payload.collection_method not in (None, "physical", "home_pickup"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "collection_method must be 'physical' or 'home_pickup'")

    if payload.collection_method is not None:
        recommendation.details = {**recommendation.details, "collection_method": payload.collection_method}

    order = FulfilmentOrder(
        tenant_id=current.tenant_id,
        member_id=recommendation.member_id,
        recommendation_id=recommendation.id,
        provider_id=provider.id,
        kind=FulfilmentKind.PHARMACY if recommendation.kind == RecommendationKind.PRESCRIPTION else FulfilmentKind.LABORATORY,
        status=FulfilmentStatus.PLACED,
        delivery_address=payload.delivery_address,
    )
    db.add(order)
    db.flush()

    audit.record(
        db,
        tenant_id=current.tenant_id,
        actor_user_id=current.user_id,
        action="recommendation.fulfilment_chosen",
        resource_type="fulfilment_order",
        resource_id=str(order.id),
        context={"provider_id": str(provider.id)},
    )
    db.commit()

    return RecommendationOut(
        id=recommendation.id,
        kind=recommendation.kind,
        details=recommendation.details,
        requires_preauth=recommendation.requires_preauth,
        created_at=recommendation.created_at,
        fulfilment=FulfilmentOut(
            order_id=order.id,
            status=order.status,
            provider_name=provider.name,
            provider_location=provider.location,
            external_order_id=order.external_order_id,
            result_ref=order.result_ref,
            fulfilled_at=order.fulfilled_at,
            delivery_address=order.delivery_address,
        ),
    )


@router.post("/external-prescription", response_model=RecommendationOut, status_code=status.HTTP_201_CREATED)
def create_external_prescription(
    payload: ExternalPrescriptionCreate,
    current: CurrentUser = Depends(require_roles(UserRole.MEMBER)),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> RecommendationOut:
    """A member logging a prescription from a doctor they saw OUTSIDE this
    system — consultation_id stays null (there's no consultation to link),
    same as a self-requested lab order. Once created it flows through the
    exact same pharmacy-choice/tracking/inquiry-chat path as any other
    prescription — nothing pharmacy-side needs to know it was external.
    """
    if user.member_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No member record linked to this account")
    if not payload.file_id and not (payload.drug_name and payload.drug_name.strip()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Upload a photo/PDF or enter the medication name")

    if payload.file_id is not None:
        upload = db.query(UploadedFile).filter(
            UploadedFile.id == payload.file_id, UploadedFile.tenant_id == current.tenant_id
        ).first()
        if upload is None or upload.owner_user_id != current.user_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Uploaded file not found")

    recommendation = ClinicalRecommendation(
        tenant_id=current.tenant_id,
        consultation_id=None,
        member_id=user.member_id,
        kind=RecommendationKind.PRESCRIPTION,
        details={
            "ref": f"RX-{uuid.uuid4().hex[:8].upper()}",
            "drug": payload.drug_name or "Uploaded prescription (see file)",
            "dose": payload.dosage or "See uploaded prescription",
            "by": payload.prescribed_by or "External — uploaded by member",
            "external_upload": True,
            "file_id": str(payload.file_id) if payload.file_id else None,
        },
    )
    db.add(recommendation)
    db.flush()

    audit.record(
        db, tenant_id=current.tenant_id, actor_user_id=current.user_id,
        action="prescription.external_upload", resource_type="clinical_recommendation",
        resource_id=str(recommendation.id), context={"drug_name": payload.drug_name},
    )
    db.commit()

    return RecommendationOut(
        id=recommendation.id,
        kind=recommendation.kind,
        details=recommendation.details,
        requires_preauth=recommendation.requires_preauth,
        created_at=recommendation.created_at,
        fulfilment=None,
    )
