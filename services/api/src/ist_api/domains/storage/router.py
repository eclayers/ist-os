"""Presigned S3 / RustFS upload router."""

from __future__ import annotations

import re
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends

from ist_api.core.deps import get_storage
from ist_api.core.security import AuthPrincipal, get_current_principal
from ist_api.core.storage import S3StorageClient
from ist_api.domains.storage.schemas import PresignUploadRequest, PresignUploadResponse

router = APIRouter(prefix="/api/v1/storage", tags=["storage"])
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]")


@router.post("/presign-upload", response_model=PresignUploadResponse)
async def presign_upload_route(
    req: PresignUploadRequest,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    storage: Annotated[S3StorageClient, Depends(get_storage)],
) -> PresignUploadResponse:
    """Issue a short-lived presigned PUT URL against RustFS (dev) or AWS S3 ap-south-1."""
    safe_name = _SAFE_FILENAME_RE.sub("_", req.filename)[:80] or "upload.bin"
    object_key = (
        f"campuses/{principal.campus_id}/{req.purpose.lower()}/"
        f"{principal.user_id}/{uuid4().hex}_{safe_name}"
    )
    upload_url = await storage.create_presigned_put_url(
        object_key=object_key,
        content_type=req.content_type,
        expires_in=300,
    )
    return PresignUploadResponse(
        object_key=object_key,
        upload_url=upload_url,
        expires_in=300,
    )
