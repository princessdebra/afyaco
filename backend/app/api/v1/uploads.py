import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_db_user, get_current_user
from app.models.clinical import UploadedFile
from app.models.user import User, UserRole
from app.schemas.upload import UploadCreate, UploadOut
from app.services import uploads as upload_service

router = APIRouter(prefix="/uploads", tags=["uploads"])


@router.post("", response_model=UploadOut, status_code=status.HTTP_201_CREATED)
def create_upload(
    payload: UploadCreate,
    current: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UploadedFile:
    record = upload_service.save_upload(
        db, tenant_id=current.tenant_id, owner_user_id=current.user_id,
        content_base64=payload.content_base64, content_type=payload.content_type, filename=payload.filename,
    )
    db.commit()
    db.refresh(record)
    return record


@router.get("/{upload_id}")
def get_upload(
    upload_id: uuid.UUID,
    current: CurrentUser = Depends(get_current_user),
    user: User = Depends(get_current_db_user),
    db: Session = Depends(get_db),
) -> Response:
    record = db.query(UploadedFile).filter(
        UploadedFile.id == upload_id, UploadedFile.tenant_id == current.tenant_id
    ).first()
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    if record.owner_user_id != current.user_id and current.role not in (UserRole.INSURER_OPS, UserRole.TENANT_ADMIN):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not your file")
    return Response(content=upload_service.read_upload_bytes(record), media_type=record.content_type)
