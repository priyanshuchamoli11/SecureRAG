from dataclasses import dataclass
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import set_tenant_context
from app.models.document import Document, DocumentChunk
from app.models.user import User
from app.services.audit_service import record_audit_event
from app.services.document_service import authorized_read_filter
from app.services.embedding_service import generate_query_embedding


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    filename: str
    chunk_index: int
    page_number: int
    content: str
    similarity: float


def search_authorized_chunks(
    db: Session,
    *,
    query: str,
    actor: User,
    top_k: int = 5,
    document_id: uuid.UUID | None = None,
    min_similarity: float | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    record_audit: bool = True,
) -> list[RetrievedChunk]:
    """Run tenant-isolated, permission-aware pgvector cosine similarity search.

    Organization isolation (RLS) and document access restrictions are enforced
    INSIDE the SQL query — unauthorized chunks are never retrieved into Python.
    """
    actor_org_id = actor.organization_id
    actor_id = actor.id
    query_vector = generate_query_embedding(query)

    set_tenant_context(db, actor_org_id)
    distance_expr = DocumentChunk.embedding.cosine_distance(query_vector).label("distance")

    conditions = [
        DocumentChunk.organization_id == actor_org_id,
        Document.organization_id == actor_org_id,
        Document.status == "ready",
        DocumentChunk.embedding.is_not(None),
        authorized_read_filter(actor),
    ]
    if document_id is not None:
        conditions.append(Document.id == document_id)
    if min_similarity is not None:
        max_distance = max(0.0, min(2.0, 1.0 - min_similarity))
        conditions.append(DocumentChunk.embedding.cosine_distance(query_vector) <= max_distance)

    stmt = (
        select(
            DocumentChunk.id,
            Document.id,
            Document.title,
            Document.filename,
            DocumentChunk.chunk_index,
            DocumentChunk.page_number,
            DocumentChunk.content,
            distance_expr,
        )
        .join(
            Document,
            (Document.id == DocumentChunk.document_id)
            & (Document.organization_id == DocumentChunk.organization_id),
        )
        .where(*conditions)
        .order_by(distance_expr.asc())
        .limit(top_k)
    )

    rows = db.execute(stmt).all()
    results = [
        RetrievedChunk(
            chunk_id=row[0],
            document_id=row[1],
            document_title=row[2],
            filename=row[3],
            chunk_index=row[4],
            page_number=row[5],
            content=row[6],
            similarity=round(max(-1.0, min(1.0, 1.0 - float(row[7]))), 6),
        )
        for row in rows
    ]

    if record_audit:
        record_audit_event(
            db,
            action="document.search",
            status="success",
            organization_id=actor_org_id,
            user_id=actor_id,
            resource_type="document" if document_id else "document_chunk",
            resource_id=str(document_id) if document_id else None,
            ip_address=ip_address,
            user_agent=user_agent,
            details={"top_k": top_k, "result_count": len(results)},
            commit=True,
        )
    return results
