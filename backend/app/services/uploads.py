import base64
import os
import uuid

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.clinical import UploadedFile

ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}


def save_upload(
    db: Session, *, tenant_id: uuid.UUID, owner_user_id: uuid.UUID,
    content_base64: str, content_type: str, filename: str | None,
) -> UploadedFile:
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unsupported file type: {content_type}")
    try:
        raw = base64.b64decode(content_base64, validate=True)
    except Exception:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid base64 content") from None
    if len(raw) > settings.max_upload_bytes:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large")

    os.makedirs(settings.uploads_dir, exist_ok=True)
    disk_name = f"{uuid.uuid4()}"
    disk_path = os.path.join(settings.uploads_dir, disk_name)
    with open(disk_path, "wb") as f:
        f.write(raw)

    record = UploadedFile(
        tenant_id=tenant_id,
        owner_user_id=owner_user_id,
        content_type=content_type,
        byte_size=len(raw),
        disk_path=disk_path,
        original_filename=filename,
    )
    db.add(record)
    db.flush()
    return record


def read_upload_bytes(record: UploadedFile) -> bytes:
    with open(record.disk_path, "rb") as f:
        return f.read()
