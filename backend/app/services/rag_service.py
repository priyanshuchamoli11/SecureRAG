from datetime import datetime, timezone
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database import set_tenant_context
from app.models.chat import ChatMessage, ChatSession
from app.models.user import User
from app.services.audit_service import record_audit_event
from app.services.errors import NotFoundError
from app.services.llm_service import build_rag_prompt, generate_gemini_answer
from app.services.retrieval_service import RetrievedChunk, search_authorized_chunks

NO_AUTHORIZED_CONTEXT_MESSAGE = (
    "I couldn't find any authorized document content relevant to your question."
)


def _make_excerpt(content: str, max_len: int = 240) -> str:
    collapsed = " ".join(content.split())
    if len(collapsed) <= max_len:
        return collapsed
    return collapsed[: max_len - 3].rstrip() + "..."


def _build_citations(chunks: list[RetrievedChunk]) -> list[dict[str, Any]]:
    return [
        {
            "source_id": f"S{idx}",
            "chunk_id": str(chunk.chunk_id),
            "document_id": str(chunk.document_id),
            "document_title": chunk.document_title,
            "filename": chunk.filename,
            "chunk_index": chunk.chunk_index,
            "page_number": chunk.page_number,
            "similarity": chunk.similarity,
            "excerpt": _make_excerpt(chunk.content),
        }
        for idx, chunk in enumerate(chunks, start=1)
    ]


def _get_owned_session(
    db: Session,
    *,
    session_id: uuid.UUID,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
) -> ChatSession | None:
    set_tenant_context(db, organization_id)
    stmt = select(ChatSession).where(
        ChatSession.id == session_id,
        ChatSession.organization_id == organization_id,
        ChatSession.user_id == user_id,
    )
    return db.execute(stmt).scalar_one_or_none()


def answer_question(
    db: Session,
    *,
    question: str,
    actor: User,
    session_id: uuid.UUID | None = None,
    top_k: int | None = None,
    document_id: uuid.UUID | None = None,
    min_similarity: float | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[ChatSession, ChatMessage, bool]:
    """Execute the permission-aware RAG pipeline strictly on authorized chunks.

    Sequence (AGENTS.md):
      1. Caller already authenticated & checked for ``chat:query``.
      2. Bind tenant RLS context to server-side ``actor.organization_id``.
      3. Embed question & retrieve authorized chunks in SQL (never post-filtered).
      4. Send ONLY authorized chunks to Gemini (skip LLM if 0 chunks match).
      5. Persist session, messages, citations, and sanitized audit log.
    """
    settings = get_settings()
    actor_org_id = actor.organization_id
    actor_id = actor.id
    effective_top_k = top_k if top_k is not None else settings.rag_top_k
    effective_min_sim = min_similarity if min_similarity is not None else settings.rag_min_similarity

    # Validate session ownership before retrieval/LLM work so callers cannot probe others' sessions.
    if session_id is not None:
        existing_session = _get_owned_session(
            db,
            session_id=session_id,
            organization_id=actor_org_id,
            user_id=actor_id,
        )
        if existing_session is None:
            raise NotFoundError("Chat session not found.")
        target_session_id = existing_session.id
    else:
        target_session_id = None

    retrieved_chunks = search_authorized_chunks(
        db,
        query=question,
        actor=actor,
        top_k=effective_top_k,
        document_id=document_id,
        min_similarity=effective_min_sim,
        ip_address=ip_address,
        user_agent=user_agent,
        record_audit=False,
    )
    # End the read transaction immediately so no DB snapshot or locks remain open
    # while awaiting the external Gemini HTTP call.
    db.rollback()

    if retrieved_chunks:
        user_prompt, included_chunks = build_rag_prompt(
            question,
            retrieved_chunks,
            max_context_chars=settings.rag_max_context_chars,
        )
        answer_text = generate_gemini_answer(user_prompt)
        citations = _build_citations(included_chunks)
        llm_called = True
    else:
        answer_text = NO_AUTHORIZED_CONTEXT_MESSAGE
        citations = []
        llm_called = False

    set_tenant_context(db, actor_org_id)
    if target_session_id is None:
        clean_title = " ".join(question.split())[:200] or "New Conversation"
        session = ChatSession(
            id=uuid.uuid4(),
            organization_id=actor_org_id,
            user_id=actor_id,
            title=clean_title,
        )
        db.add(session)
        db.flush()
        target_session_id = session.id
    else:
        session = _get_owned_session(
            db,
            session_id=target_session_id,
            organization_id=actor_org_id,
            user_id=actor_id,
        )
        if session is None:
            raise NotFoundError("Chat session not found.")
        session.updated_at = datetime.now(timezone.utc)

    user_msg = ChatMessage(
        organization_id=actor_org_id,
        session_id=target_session_id,
        role="user",
        content=question.strip(),
        citations=None,
    )
    assistant_msg = ChatMessage(
        organization_id=actor_org_id,
        session_id=target_session_id,
        role="assistant",
        content=answer_text,
        citations=citations,
    )
    assistant_msg_id = uuid.uuid4()
    assistant_msg.id = assistant_msg_id
    db.add_all([user_msg, assistant_msg])

    record_audit_event(
        db,
        action="chat.query",
        status="success",
        organization_id=actor_org_id,
        user_id=actor_id,
        resource_type="chat_session",
        resource_id=str(target_session_id),
        ip_address=ip_address,
        user_agent=user_agent,
        details={
            "top_k": effective_top_k,
            "citation_count": len(citations),
            "llm_called": llm_called,
            "scoped_document_id": str(document_id) if document_id else None,
        },
    )
    db.commit()

    # Re-bind transaction-local RLS context before reloading expired ORM objects.
    set_tenant_context(db, actor_org_id)
    loaded_session = db.execute(
        select(ChatSession).where(
            ChatSession.id == target_session_id,
            ChatSession.organization_id == actor_org_id,
            ChatSession.user_id == actor_id,
        )
    ).scalar_one()
    loaded_message = db.execute(
        select(ChatMessage).where(
            ChatMessage.id == assistant_msg_id,
            ChatMessage.organization_id == actor_org_id,
        )
    ).scalar_one()
    return loaded_session, loaded_message, llm_called


def list_chat_sessions(db: Session, *, actor: User) -> list[ChatSession]:
    set_tenant_context(db, actor.organization_id)
    stmt = (
        select(ChatSession)
        .where(
            ChatSession.organization_id == actor.organization_id,
            ChatSession.user_id == actor.id,
        )
        .order_by(ChatSession.updated_at.desc(), ChatSession.created_at.desc())
    )
    return list(db.execute(stmt).scalars().all())


def get_chat_session_with_messages(
    db: Session,
    session_id: uuid.UUID,
    *,
    actor: User,
) -> tuple[ChatSession, list[ChatMessage]]:
    session = _get_owned_session(
        db,
        session_id=session_id,
        organization_id=actor.organization_id,
        user_id=actor.id,
    )
    if session is None:
        raise NotFoundError("Chat session not found.")

    messages = list(
        db.execute(
            select(ChatMessage)
            .where(
                ChatMessage.session_id == session_id,
                ChatMessage.organization_id == actor.organization_id,
            )
            .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        )
        .scalars()
        .all()
    )
    return session, messages


def delete_chat_session(db: Session, session_id: uuid.UUID, *, actor: User) -> None:
    session = _get_owned_session(
        db,
        session_id=session_id,
        organization_id=actor.organization_id,
        user_id=actor.id,
    )
    if session is None:
        raise NotFoundError("Chat session not found.")
    db.delete(session)
    db.commit()
