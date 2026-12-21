"""Approval workflow for wellbeing content (Parts D and E of the wellbeing content catalogue).

The rule this enforces: an item is published to the recommendation engine only
once EVERY review area in its `required_reviews` has recorded an `approve`
decision for the item's CURRENT version. Any other decision, a missing area, or
a version bump holds it back. Nothing here can be bypassed by the model - the
chatbot only ever sees rows whose `approval_status` is `approved`.
"""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.content_review import DECISIONS, ITEM_TYPES, REVIEW_AREAS, ContentReview
from app.models.user import User
from app.models.wellbeing import WellbeingChallenge, WellbeingIntervention
from app.services import audit
from app.services.wellbeing import WellbeingError

MODELS = {"microstep": WellbeingIntervention, "challenge": WellbeingChallenge}
DEFAULT_REVIEW_INTERVAL = timedelta(days=365)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _model(item_type: str):
    if item_type not in ITEM_TYPES:
        raise WellbeingError(f"Unknown item type '{item_type}'")
    return MODELS[item_type]


def get_item(db: Session, tenant_id: uuid.UUID, item_type: str, item_id: uuid.UUID):
    model = _model(item_type)
    item = db.query(model).filter(model.id == item_id, model.tenant_id == tenant_id).first()
    if item is None:
        raise WellbeingError("Content item not found")
    return item


def latest_reviews(db: Session, tenant_id: uuid.UUID, item_type: str, item_id: uuid.UUID, version: int) -> dict[str, ContentReview]:
    """The most recent decision per area, for this version only. Decisions made
    against an earlier version never count towards publishing the current one."""
    rows = (
        db.query(ContentReview)
        .filter(
            ContentReview.tenant_id == tenant_id, ContentReview.item_type == item_type,
            ContentReview.item_id == item_id, ContentReview.item_version == version,
        )
        .order_by(ContentReview.reviewed_at)
        .all()
    )
    out: dict[str, ContentReview] = {}
    for row in rows:
        out[row.area] = row  # later rows overwrite earlier ones
    return out


def status(db: Session, tenant_id: uuid.UUID, item_type: str, item) -> dict:
    required = list(item.required_reviews or [])
    latest = latest_reviews(db, tenant_id, item_type, item.id, item.version)
    areas = []
    for area in required:
        row = latest.get(area)
        areas.append({
            "area": area,
            "label": REVIEW_AREAS.get(area, area),
            "decision": row.decision if row else None,
            "comments": row.comments if row else None,
            "reviewer": row.reviewer_name if row else None,
            "reviewed_at": row.reviewed_at.isoformat() if row else None,
        })
    approved = bool(required) and all(a["decision"] == "approve" for a in areas)
    blocking = [a["area"] for a in areas if a["decision"] in ("amend", "reject", "return")]
    overdue = bool(item.next_review_date and item.next_review_date < _now())
    return {
        "areas": areas,
        "approved_by_review": approved,
        "outstanding": [a["area"] for a in areas if a["decision"] is None],
        "blocking": blocking,
        "review_overdue": overdue,
        "next_review_date": item.next_review_date.isoformat() if item.next_review_date else None,
    }


def recompute(db: Session, tenant_id: uuid.UUID, item_type: str, item) -> str:
    """Publishes or unpublishes the item from its reviews. A retired item stays
    retired - retiring is a deliberate act, not a review outcome."""
    if item.approval_status == "retired":
        return item.approval_status
    state = status(db, tenant_id, item_type, item)
    if state["approved_by_review"]:
        item.approval_status = "approved"
        latest = latest_reviews(db, tenant_id, item_type, item.id, item.version)
        final = latest.get("final")
        item.reviewed_by = final.reviewer_name if final else "content review"
        item.reviewed_at = max(r.reviewed_at for r in latest.values())
        dates = [r.next_review_date for r in latest.values() if r.next_review_date]
        item.next_review_date = min(dates) if dates else item.reviewed_at + DEFAULT_REVIEW_INTERVAL
    else:
        item.approval_status = "draft"
        item.reviewed_by = None
        item.reviewed_at = None
    db.flush()
    return item.approval_status


def record_decision(
    db: Session, *, tenant_id: uuid.UUID, user: User, item_type: str, item_id: uuid.UUID,
    area: str, decision: str, comments: str | None = None, next_review_date: datetime | None = None,
) -> dict:
    if area not in REVIEW_AREAS:
        raise WellbeingError(f"Unknown review area '{area}'")
    if decision not in DECISIONS:
        raise WellbeingError(f"Unknown decision '{decision}'. Valid: {', '.join(DECISIONS)}")
    if area not in (user.content_review_areas or []):
        raise WellbeingError(f"You are not authorised to sign off the '{REVIEW_AREAS[area]}' review")
    item = get_item(db, tenant_id, item_type, item_id)
    if area not in (item.required_reviews or []):
        raise WellbeingError("That review area does not apply to this item")
    if decision != "approve" and not (comments or "").strip():
        raise WellbeingError("Please say why - a comment is required unless you are approving")

    db.add(ContentReview(
        tenant_id=tenant_id, item_type=item_type, item_id=item.id, item_version=item.version,
        area=area, decision=decision, comments=(comments or None) and comments[:4000],
        reviewer_user_id=user.id, reviewer_name=user.full_name or user.email,
        reviewed_at=_now(), next_review_date=next_review_date,
    ))
    db.flush()
    new_status = recompute(db, tenant_id, item_type, item)
    audit.record(
        db, tenant_id=tenant_id, actor_user_id=user.id, action=f"wellbeing_content.{decision}",
        resource_type=item_type, resource_id=str(item.id),
        context={"area": area, "version": item.version, "approval_status": new_status},
    )
    return {"approval_status": new_status, **status(db, tenant_id, item_type, item)}


def _item_out(db: Session, tenant_id: uuid.UUID, item_type: str, item, full: bool) -> dict:
    out = {
        "id": str(item.id), "item_type": item_type, "code": item.code, "title": item.title,
        "area": item.area if item_type == "challenge" else item.category,
        "approval_status": item.approval_status, "version": item.version,
        **status(db, tenant_id, item_type, item),
    }
    if full:
        out["description"] = item.description
        out["safety_notes"] = item.safety_notes or []
        if item_type == "microstep":
            out["duration"] = item.duration_label or f"{item.duration_minutes} minutes"
            out["follow_up_question"] = item.follow_up_question
        else:
            out["intro"] = item.intro
            out["daily_plan"] = item.daily_plan or []
            out["duration_days"] = item.duration_days
            out["target_days"] = item.target_days
            out["difficulty"] = item.difficulty
            out["badge"] = item.badge
            out["review_note"] = item.review_note
            out["tracking"] = item.tracking
    return out


def list_items(db: Session, tenant_id: uuid.UUID, *, item_type: str | None = None, state: str = "all") -> list[dict]:
    """state: all | pending (not yet publishable) | approved | retired."""
    items: list[dict] = []
    for kind, model in MODELS.items():
        if item_type and kind != item_type:
            continue
        rows = (
            db.query(model)
            .filter(model.tenant_id == tenant_id)
            .order_by(model.code)
            .all()
        )
        for row in rows:
            data = _item_out(db, tenant_id, kind, row, full=True)
            if state == "approved" and data["approval_status"] != "approved":
                continue
            if state == "retired" and data["approval_status"] != "retired":
                continue
            if state == "pending" and data["approval_status"] in ("approved", "retired"):
                continue
            items.append(data)
    items.sort(key=lambda d: (d["item_type"], d["code"]))
    return items


def summary(db: Session, tenant_id: uuid.UUID) -> dict:
    items = list_items(db, tenant_id)
    per_area: dict[str, int] = {}
    for item in items:
        if item["approval_status"] == "retired":
            continue
        for area in item["outstanding"]:
            per_area[area] = per_area.get(area, 0) + 1
    return {
        "total": len(items),
        "approved": sum(1 for i in items if i["approval_status"] == "approved"),
        "pending": sum(1 for i in items if i["approval_status"] == "draft"),
        "retired": sum(1 for i in items if i["approval_status"] == "retired"),
        "blocked": sum(1 for i in items if i["blocking"]),
        "review_overdue": sum(1 for i in items if i["review_overdue"]),
        "outstanding_by_area": per_area,
    }


def set_reviewer_areas(db: Session, tenant_id: uuid.UUID, actor: User, user_id: uuid.UUID, areas: list[str]) -> dict:
    unknown = [a for a in areas if a not in REVIEW_AREAS]
    if unknown:
        raise WellbeingError(f"Unknown review area(s): {', '.join(unknown)}")
    target = db.query(User).filter(User.id == user_id, User.tenant_id == tenant_id).first()
    if target is None:
        raise WellbeingError("Staff user not found")
    from app.models.user import UserRole

    if target.role == UserRole.MEMBER:
        raise WellbeingError("Members cannot be content reviewers")
    target.content_review_areas = sorted(set(areas))
    audit.record(
        db, tenant_id=tenant_id, actor_user_id=actor.id, action="wellbeing_content.reviewer_areas_changed",
        resource_type="user", resource_id=str(target.id), context={"areas": target.content_review_areas},
    )
    db.flush()
    return {"user_id": str(target.id), "full_name": target.full_name, "areas": target.content_review_areas}
