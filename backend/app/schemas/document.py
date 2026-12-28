from datetime import datetime
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

AccessScope = Literal["org", "restricted"]


class DocumentCreateRequest(BaseModel):
    """Register document metadata for permission management (PDF upload arrives in Phase 3)."""

    title: str = Field(..., min_length=2, max_length=255)
    filename: str = Field(..., min_length=1, max_length=255)
    content_type: str = Field(default="application/pdf", min_length=3, max_length=120)
    file_size_bytes: int = Field(default=0, ge=0)
    access_scope: AccessScope = "restricted"

    @field_validator("title", "filename", "content_type")
    @classmethod
    def strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value must not be blank.")
        return cleaned


class DocumentUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=255)
    access_scope: AccessScope | None = None

    @field_validator("title")
    @classmethod
    def strip_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Title must contain at least 2 non-whitespace characters.")
        return cleaned


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    uploaded_by_user_id: uuid.UUID | None
    title: str
    filename: str
    content_type: str
    file_size_bytes: int
    page_count: int | None = None
    status: str
    access_scope: str
    created_at: datetime
    updated_at: datetime


class DocumentChunkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    chunk_index: int
    page_number: int
    content: str
    char_count: int
    embedding_model: str | None = None
    has_embedding: bool = False
    created_at: datetime


class DocumentUploadResponse(BaseModel):
    document: DocumentResponse
    chunk_count: int
    embedded_count: int = 0


class DocumentSearchRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)
    document_id: uuid.UUID | None = None
    min_similarity: float | None = Field(default=None, ge=-1.0, le=1.0)

    @field_validator("query")
    @classmethod
    def strip_query(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Query must contain at least 2 non-whitespace characters.")
        return cleaned


class DocumentSearchResult(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    filename: str
    chunk_index: int
    page_number: int
    content: str
    similarity: float


class DocumentSearchResponse(BaseModel):
    results: list[DocumentSearchResult]
    result_count: int


class DocumentPermissionEntry(BaseModel):
    role_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    can_read: bool = True
    can_manage: bool = False

    @model_validator(mode="after")
    def validate_grantee(self) -> "DocumentPermissionEntry":
        has_role = self.role_id is not None
        has_user = self.user_id is not None
        if has_role == has_user:
            raise ValueError("Specify exactly one of role_id or user_id per permission entry.")
        return self


class DocumentPermissionsUpdateRequest(BaseModel):
    grants: list[DocumentPermissionEntry] = Field(default_factory=list)


class DocumentPermissionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    document_id: uuid.UUID
    role_id: uuid.UUID | None
    user_id: uuid.UUID | None
    can_read: bool
    can_manage: bool
    granted_by_user_id: uuid.UUID | None
    created_at: datetime
