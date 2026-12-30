from datetime import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CitationResponse(BaseModel):
    source_id: str
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    filename: str
    chunk_index: int
    page_number: int
    similarity: float
    excerpt: str


class ChatQueryRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
    session_id: uuid.UUID | None = None
    top_k: int | None = Field(default=None, ge=1, le=20)
    document_id: uuid.UUID | None = None
    min_similarity: float | None = Field(default=None, ge=-1.0, le=1.0)

    @field_validator("question")
    @classmethod
    def strip_question(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Question must contain at least 2 non-whitespace characters.")
        return cleaned


class ChatSessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    user_id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ChatMessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    role: str
    content: str
    citations: list[CitationResponse] | None = None
    created_at: datetime


class ChatQueryResponse(BaseModel):
    session_id: uuid.UUID
    message_id: uuid.UUID
    answer: str
    citations: list[CitationResponse]
    llm_called: bool
    created_at: datetime


class ChatSessionDetailResponse(BaseModel):
    session: ChatSessionResponse
    messages: list[ChatMessageResponse]
