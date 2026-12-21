import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_db_user, require_roles
from app.models.content_review import DECISIONS, REVIEW_AREAS
from app.models.user import User, UserRole
from app.services import content_review
from app.services.wellbeing import WellbeingError

router = APIRouter(prefix="/wellness/content", tags=["wellness-content"])

# Staff who may SEE the review queue. Recording a decision additionally requires
# the specific area to be assigned to that user by a tenant admin.
REVIEW_STAFF_ROLES = (UserRole.INSURER_OPS, UserRole.TENANT_ADMIN, UserRole.CLINICIAN)


class DecisionIn(BaseModel):
    area: str
    decision: str
    comments: str | None = None
    next_review_date: datetime | None = None


class ReviewerAreasIn(BaseModel):
    areas: list[str]


def _wb(call):
    try:
        return call()
    except WellbeingError as exc:
        text = str(exc)
        code = status.HTTP_403_FORBIDDEN if "not authorised" in text else status.HTTP_400_BAD_REQUEST
        raise HTTPException(code, text)


@router.get("/meta")
def meta(
    current: CurrentUser = Depends(require_roles(*REVIEW_STAFF_ROLES)),
    user: User = Depends(get_current_db_user),
) -> dict:
    """Review areas, decision options and what this reviewer may sign off."""
    return {
        "areas": [{"area": a, "label": label} for a, label in REVIEW_AREAS.items()],
        "decisions": [{"decision": d, "label": label} for d, label in DECISIONS.items()],
        "my_areas": user.content_review_areas or [],
        "can_assign_reviewers": user.role == UserRole.TENANT_ADMIN,
    }


@router.get("/summary")
def summary(
    current: CurrentUser = Depends(require_roles(*REVIEW_STAFF_ROLES)), db: Session = Depends(get_db),
) -> dict:
    return content_review.summary(db, current.tenant_id)


@router.get("/items")
def list_items(
    item_type: str | None = None, state: str = "all",
    current: CurrentUser = Depends(require_roles(*REVIEW_STAFF_ROLES)), db: Session = Depends(get_db),
) -> list[dict]:
    return _wb(lambda: content_review.list_items(db, current.tenant_id, item_type=item_type, state=state))


@router.post("/items/{item_type}/{item_id}/review")
def review_item(
    item_type: str, item_id: uuid.UUID, payload: DecisionIn,
    current: CurrentUser = Depends(require_roles(*REVIEW_STAFF_ROLES)),
    user: User = Depends(get_current_db_user), db: Session = Depends(get_db),
) -> dict:
    """Record one reviewer's decision. The item is published only once every
    required area has approved this version."""
    result = _wb(lambda: content_review.record_decision(
        db, tenant_id=current.tenant_id, user=user, item_type=item_type, item_id=item_id,
        area=payload.area, decision=payload.decision, comments=payload.comments,
        next_review_date=payload.next_review_date,
    ))
    db.commit()
    return result


@router.get("/reviewers")
def list_reviewers(
    current: CurrentUser = Depends(require_roles(UserRole.TENANT_ADMIN)), db: Session = Depends(get_db),
) -> list[dict]:
    rows = (
        db.query(User)
        .filter(User.tenant_id == current.tenant_id, User.role != UserRole.MEMBER)
        .order_by(User.full_name)
        .all()
    )
    return [
        {"user_id": str(u.id), "full_name": u.full_name, "email": u.email, "role": u.role.value,
         "areas": u.content_review_areas or []}
        for u in rows
    ]


@router.patch("/reviewers/{user_id}")
def set_reviewer_areas(
    user_id: uuid.UUID, payload: ReviewerAreasIn,
    current: CurrentUser = Depends(require_roles(UserRole.TENANT_ADMIN)),
    user: User = Depends(get_current_db_user), db: Session = Depends(get_db),
) -> dict:
    result = _wb(lambda: content_review.set_reviewer_areas(db, current.tenant_id, user, user_id, payload.areas))
    db.commit()
    return result
