import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.core.dependencies import require_permission
from app.database import get_db
from app.models.user import User
from app.routers.helpers import client_ip, user_agent
from app.schemas.chat import (
    ChatMessageResponse,
    ChatQueryRequest,
    ChatQueryResponse,
    ChatSessionDetailResponse,
    ChatSessionResponse,
    CitationResponse,
)
from app.services.errors import LLMConfigurationError, LLMProviderError, NotFoundError
from app.services.rag_service import (
    answer_question,
    delete_chat_session,
    get_chat_session_with_messages,
    list_chat_sessions,
)

router = APIRouter(prefix="/api/v1/chat", tags=["Chat & RAG"])


@router.post("/query", response_model=ChatQueryResponse)
def chat_query_endpoint(
    payload: ChatQueryRequest,
    request: Request,
    current_user: User = Depends(require_permission("chat:query")),
    db: Session = Depends(get_db),
) -> ChatQueryResponse:
    """Ask a question answered strictly from authorized document chunks with citations."""
    try:
        session, assistant_message, llm_called = answer_question(
            db,
            question=payload.question,
            actor=current_user,
            session_id=payload.session_id,
            top_k=payload.top_k,
            document_id=payload.document_id,
            min_similarity=payload.min_similarity,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except LLMConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except LLMProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    raw_citations = assistant_message.citations or []
    return ChatQueryResponse(
        session_id=session.id,
        message_id=assistant_message.id,
        answer=assistant_message.content,
        citations=[CitationResponse.model_validate(c) for c in raw_citations],
        llm_called=llm_called,
        created_at=assistant_message.created_at,
    )


@router.get("/sessions", response_model=list[ChatSessionResponse])
def list_sessions_endpoint(
    current_user: User = Depends(require_permission("chat:query")),
    db: Session = Depends(get_db),
) -> list[ChatSessionResponse]:
    """List the authenticated user's own chat sessions inside their organization."""
    sessions = list_chat_sessions(db, actor=current_user)
    return [ChatSessionResponse.model_validate(s) for s in sessions]


@router.get("/sessions/{session_id}", response_model=ChatSessionDetailResponse)
def get_session_endpoint(
    session_id: uuid.UUID,
    current_user: User = Depends(require_permission("chat:query")),
    db: Session = Depends(get_db),
) -> ChatSessionDetailResponse:
    """Return a chat session and its messages with citations (404 if not owned by caller)."""
    try:
        session, messages = get_chat_session_with_messages(db, session_id, actor=current_user)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return ChatSessionDetailResponse(
        session=ChatSessionResponse.model_validate(session),
        messages=[ChatMessageResponse.model_validate(m) for m in messages],
    )


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session_endpoint(
    session_id: uuid.UUID,
    current_user: User = Depends(require_permission("chat:query")),
    db: Session = Depends(get_db),
) -> Response:
    """Delete a chat session owned by the authenticated user."""
    try:
        delete_chat_session(db, session_id, actor=current_user)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
