import uuid

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_db_user, get_current_user, get_ws_current_user, require_roles
from app.models.consultation import ClinicalRecommendation
from app.models.fulfilment import FulfilmentOrder
from app.models.fulfilment_message import FulfilmentMessage, FulfilmentSenderRole
from app.models.member import Member
from app.models.notification import NotificationType
from app.models.provider import Provider
from app.models.user import User, UserRole
from app.schemas.fulfilment_message import FulfilmentMessageOut
from app.services import fulfilment_messages as fulfilment_chat_service
from app.services import notifications as notification_service
from app.services.fulfilment_hub import hub

router = APIRouter(prefix="/fulfilment-orders", tags=["fulfilment-messages"])

PROVIDER_STAFF_ROLES = (UserRole.PHARMACY, UserRole.LABORATORY, UserRole.CLINICIAN, UserRole.PROVIDER_PARTICIPANT)


class OrderOut(BaseModel):
    id: uuid.UUID
    kind: str
    status: str
    item_name: str | None
    provider_name: str | None
    provider_location: str | None
    member_name: str | None
    delivery_address: str | None
    unread_count: int = 0


@router.get("/mine", response_model=list[OrderOut])
def list_my_orders(
    current: CurrentUser = Depends(require_roles(*PROVIDER_STAFF_ROLES)),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> list[OrderOut]:
    """Pharmacy/lab staff inbox — every order placed with them, so they can
    see and reply to member inquiries about progress."""
    if user.provider_id is None:
        return []
    orders = (
        db.query(FulfilmentOrder)
        .filter(FulfilmentOrder.tenant_id == current.tenant_id, FulfilmentOrder.provider_id == user.provider_id)
        .order_by(FulfilmentOrder.created_at.desc())
        .all()
    )
    recs = {
        r.id: r for r in db.query(ClinicalRecommendation).filter(
            ClinicalRecommendation.id.in_([o.recommendation_id for o in orders])
        ).all()
    } if orders else {}
    members = {
        m.id: m for m in db.query(Member).filter(Member.id.in_([o.member_id for o in orders])).all()
    } if orders else {}
    provider = db.get(Provider, user.provider_id)
    unread_counts = dict(
        db.query(FulfilmentMessage.fulfilment_order_id, func.count(FulfilmentMessage.id))
        .filter(
            FulfilmentMessage.fulfilment_order_id.in_([o.id for o in orders]),
            FulfilmentMessage.sender_role == FulfilmentSenderRole.MEMBER,
            FulfilmentMessage.read_at.is_(None),
        )
        .group_by(FulfilmentMessage.fulfilment_order_id)
        .all()
    ) if orders else {}

    out = []
    for o in orders:
        rec = recs.get(o.recommendation_id)
        details = rec.details if rec else {}
        out.append(OrderOut(
            id=o.id,
            kind=o.kind.value,
            status=o.status.value,
            item_name=details.get("drug") or details.get("test"),
            provider_name=provider.name if provider else None,
            provider_location=provider.location if provider else None,
            member_name=members.get(o.member_id).full_name if members.get(o.member_id) else None,
            delivery_address=o.delivery_address,
            unread_count=unread_counts.get(o.id, 0),
        ))
    return out


@router.get("/{order_id}", response_model=OrderOut)
def get_order(
    order_id: uuid.UUID,
    current: CurrentUser = Depends(get_current_user),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    order = fulfilment_chat_service.authorize_order_access(
        db, tenant_id=current.tenant_id, user=user, role=current.role, order_id=order_id
    )
    rec = db.get(ClinicalRecommendation, order.recommendation_id)
    provider = db.get(Provider, order.provider_id)
    member = db.get(Member, order.member_id)
    details = rec.details if rec else {}
    return OrderOut(
        id=order.id,
        kind=order.kind.value,
        status=order.status.value,
        item_name=details.get("drug") or details.get("test"),
        provider_name=provider.name if provider else None,
        provider_location=provider.location if provider else None,
        member_name=member.full_name if member else None,
        delivery_address=order.delivery_address,
        unread_count=0,
    )


@router.get("/{order_id}/messages", response_model=list[FulfilmentMessageOut])
def get_messages(
    order_id: uuid.UUID,
    current: CurrentUser = Depends(get_current_user),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> list[FulfilmentMessageOut]:
    fulfilment_chat_service.authorize_order_access(
        db, tenant_id=current.tenant_id, user=user, role=current.role, order_id=order_id
    )
    return fulfilment_chat_service.list_messages(db, order_id)


@router.websocket("/{order_id}/ws")
async def fulfilment_chat_ws(websocket: WebSocket, order_id: uuid.UUID, db: Session = Depends(get_db)) -> None:
    current = get_ws_current_user(websocket, db)
    user = db.query(User).filter(User.id == current.user_id, User.tenant_id == current.tenant_id).first()
    if user is None:
        await websocket.close(code=1008)
        return

    try:
        order = fulfilment_chat_service.authorize_order_access(
            db, tenant_id=current.tenant_id, user=user, role=current.role, order_id=order_id
        )
    except Exception:
        await websocket.close(code=1008)
        return

    sender_role = fulfilment_chat_service.sender_role_for(current.role)
    await hub.connect(order_id, websocket)
    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type")

            if msg_type == "message":
                body = (data.get("body") or "").strip()
                if not body:
                    continue
                message = fulfilment_chat_service.create_message(
                    db, tenant_id=current.tenant_id, order_id=order_id,
                    sender_user_id=current.user_id, sender_role=sender_role, body=body,
                )
                recipient_ids = fulfilment_chat_service.resolve_counterpart_user_ids(
                    db, tenant_id=current.tenant_id, order=order, sender_role=sender_role
                )
                link = f"/provider/orders/{order.id}" if sender_role == FulfilmentSenderRole.MEMBER else f"/portal/orders/{order.id}"
                preview = body if len(body) <= 80 else f"{body[:77]}..."
                for recipient_id in recipient_ids:
                    await notification_service.notify(
                        db, tenant_id=current.tenant_id, user_id=recipient_id,
                        type=NotificationType.CHAT_MESSAGE,
                        title=f"New message from {user.full_name}",
                        body=preview, link=link,
                    )
                db.commit()
                await hub.broadcast(order_id, {
                    "type": "message",
                    "id": str(message.id),
                    "sender_role": sender_role.value,
                    "body": message.body,
                    "created_at": message.created_at.isoformat(),
                })

            elif msg_type == "read":
                newly_read = fulfilment_chat_service.mark_read(db, order_id=order_id, reader_role=sender_role)
                db.commit()
                if newly_read:
                    await hub.broadcast(order_id, {"type": "read", "reader_role": sender_role.value})
    except WebSocketDisconnect:
        pass
    finally:
        hub.disconnect(order_id, websocket)
