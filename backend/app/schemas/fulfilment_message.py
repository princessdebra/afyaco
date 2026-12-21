import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.fulfilment_message import FulfilmentSenderRole


class FulfilmentMessageOut(BaseModel):
    id: uuid.UUID
    fulfilment_order_id: uuid.UUID
    sender_role: FulfilmentSenderRole
    body: str
    created_at: datetime
    read_at: datetime | None

    class Config:
        from_attributes = True
