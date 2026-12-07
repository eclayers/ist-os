"""Pydantic 2.14.4 schemas for S3 / RustFS presigned uploads."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PresignUploadRequest(BaseModel):
    purpose: Literal["MEDICAL_CERT", "TICKET_PHOTO"]
    filename: str = Field(min_length=1, max_length=120)
    content_type: Literal["application/pdf", "image/jpeg", "image/png", "image/webp"]


class PresignUploadResponse(BaseModel):
    object_key: str
    upload_url: str
    expires_in: int
    method: Literal["PUT"] = "PUT"
