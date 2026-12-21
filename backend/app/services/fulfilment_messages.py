import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.fulfilment import FulfilmentOrder
from app.models.fulfilment_message import FulfilmentMessage, FulfilmentSenderRole
from app.models.user import User, UserRole

PROVIDER_STAFF_ROLES = (UserRole.CLINICIAN, UserRole.PROVIDER_PARTICIPANT, UserRole.PHARMACY, UserRole.LABORATORY)


def authorize_order_access(
    db: Session, *, tenant_id: uuid.UUID, user: User, role: UserRole, order_id: uuid.UUID
) -> FulfilmentOrder:
    """Only the member who placed the order, the pharmacy/lab it's placed
    with, or tenant ops/admin may read or post to its inquiry thread.
    """
    order = db.query(FulfilmentOrder).filter(
        FulfilmentOrder.id == order_id, FulfilmentOrder.tenant_id == tenant_id
    ).first()
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found")

    if role == UserRole.MEMBER:
        if user.member_id != order.member_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not your order")
    elif role in PROVIDER_STAFF_ROLES:
        if user.provider_id != order.provider_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not your order")
    elif role not in (UserRole.INSURER_OPS, UserRole.TENANT_ADMIN):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not permitted")

    return order


def sender_role_for(role: UserRole) -> FulfilmentSenderRole:
    return FulfilmentSenderRole.MEMBER if role == UserRole.MEMBER else FulfilmentSenderRole.PROVIDER_STAFF


def resolve_counterpart_user_ids(
    db: Session, *, tenant_id: uuid.UUID, order: FulfilmentOrder, sender_role: FulfilmentSenderRole
) -> list[uuid.UUID]:
    """A message FROM the member goes TO whoever's linked to the pharmacy/lab;
    a message FROM provider staff goes TO the member's own login(s)."""
    if sender_role == FulfilmentSenderRole.MEMBER:
        users = db.query(User).filter(User.tenant_id == tenant_id, User.provider_id == order.provider_id).all()
    else:
        users = db.query(User).filter(User.tenant_id == tenant_id, User.member_id == order.member_id).all()
    return [u.id for u in users]


def list_messages(db: Session, order_id: uuid.UUID) -> list[FulfilmentMessage]:
    return (
        db.query(FulfilmentMessage)
        .filter(FulfilmentMessage.fulfilment_order_id == order_id)
        .order_by(FulfilmentMessage.created_at)
        .all()
    )


def create_message(
    db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID, sender_user_id: uuid.UUID,
    sender_role: FulfilmentSenderRole, body: str,
) -> FulfilmentMessage:
    message = FulfilmentMessage(
        tenant_id=tenant_id,
        fulfilment_order_id=order_id,
        sender_user_id=sender_user_id,
        sender_role=sender_role,
        body=body,
    )
    db.add(message)
    db.flush()
    return message


def mark_read(db: Session, *, order_id: uuid.UUID, reader_role: FulfilmentSenderRole) -> int:
    query = db.query(FulfilmentMessage).filter(
        FulfilmentMessage.fulfilment_order_id == order_id,
        FulfilmentMessage.sender_role != reader_role,
        FulfilmentMessage.read_at.is_(None),
    )
    rows = query.all()
    now = datetime.now(timezone.utc)
    for row in rows:
        row.read_at = now
    db.flush()
    return len(rows)
