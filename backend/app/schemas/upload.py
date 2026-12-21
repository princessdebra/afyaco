import uuid
from datetime import datetime

from pydantic import BaseModel


class UploadCreate(BaseModel):
    content_base64: str
    content_type: str
    filename: str | None = None


class UploadOut(BaseModel):
    id: uuid.UUID
    content_type: str
    byte_size: int
    original_filename: str | None
    created_at: datetime

    class Config:
        from_attributes = True
