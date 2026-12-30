import uuid

from sqlalchemy import and_, delete, exists, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database import set_tenant_context
from app.models.document import Document, DocumentChunk, DocumentPermission
from app.models.role import Role
from app.models.user import User
from app.schemas.document import (
    AccessScope,
    DocumentCreateRequest,
    DocumentPermissionsUpdateRequest,
    DocumentUpdateRequest,
)
from app.services.audit_service import record_audit_event
from app.services.embedding_service import generate_embeddings
from app.services.errors import ForbiddenError, NotFoundError, ValidationDomainError
from app.services.pdf_processor import (
    chunk_pages,
    extract_pdf_pages,
    validate_pdf_upload,
)
from app.services.storage_service import (
    delete_stored_file,
    sanitize_display_filename,
    save_pdf_bytes,
)


def authorized_read_filter(actor: User):
    """Build SQL-level authorization predicate for reading documents in the actor's org.

    Never fetch unauthorized documents into Python to filter them later.
    """
    if "documents:manage_permissions" in actor.permission_codes:
        return Document.organization_id == actor.organization_id

    role_ids = [role.id for role in actor.roles]
    grantee_clauses = [
        and_(
            DocumentPermission.user_id == actor.id,
            DocumentPermission.can_read.is_(True),
        )
    ]
    if role_ids:
        grantee_clauses.append(
            and_(
                DocumentPermission.role_id.in_(role_ids),
                DocumentPermission.can_read.is_(True),
            )
        )

    explicit_grant = exists(
        select(DocumentPermission.id).where(
            DocumentPermission.document_id == Document.id,
            DocumentPermission.organization_id == actor.organization_id,
            or_(*grantee_clauses),
        )
    )
    return and_(
        Document.organization_id == actor.organization_id,
        or_(Document.access_scope == "org", explicit_grant),
    )


def _user_can_manage_document(db: Session, actor: User, document: Document) -> bool:
    if document.organization_id != actor.organization_id:
        return False
    if "documents:manage_permissions" in actor.permission_codes:
        return True

    role_ids = [role.id for role in actor.roles]
    grantee_clauses = [
        and_(
            DocumentPermission.user_id == actor.id,
            DocumentPermission.can_manage.is_(True),
        )
    ]
    if role_ids:
        grantee_clauses.append(
            and_(
                DocumentPermission.role_id.in_(role_ids),
                DocumentPermission.can_manage.is_(True),
            )
        )

    return bool(
        db.execute(
            select(DocumentPermission.id).where(
                DocumentPermission.document_id == document.id,
                DocumentPermission.organization_id == actor.organization_id,
                or_(*grantee_clauses),
            )
        ).first()
    )


def create_document(
    db: Session,
    payload: DocumentCreateRequest,
    *,
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Document:
    set_tenant_context(db, actor.organization_id)
    document = Document(
        organization_id=actor.organization_id,
        uploaded_by_user_id=actor.id,
        title=payload.title,
        filename=payload.filename,
        content_type=payload.content_type,
        file_size_bytes=payload.file_size_bytes,
        access_scope=payload.access_scope,
        status="pending",
    )
    db.add(document)
    db.flush()

    # Grant creator explicit manage+read access so non-admin uploaders (HR/Finance)
    # can still see the restricted document they uploaded.
    db.add(
        DocumentPermission(
            organization_id=actor.organization_id,
            document_id=document.id,
            user_id=actor.id,
            can_read=True,
            can_manage=True,
            granted_by_user_id=actor.id,
        )
    )

    actor_org_id = actor.organization_id
    doc_id = document.id
    record_audit_event(
        db,
        action="document.created",
        status="success",
        organization_id=actor_org_id,
        user_id=actor.id,
        resource_type="document",
        resource_id=str(doc_id),
        ip_address=ip_address,
        user_agent=user_agent,
        details={"access_scope": document.access_scope, "filename": document.filename},
    )
    db.commit()

    set_tenant_context(db, actor_org_id)
    return db.execute(
        select(Document).where(Document.id == doc_id, Document.organization_id == actor_org_id)
    ).scalar_one()


def list_authorized_documents(db: Session, *, actor: User) -> list[Document]:
    set_tenant_context(db, actor.organization_id)
    stmt = (
        select(Document)
        .where(authorized_read_filter(actor))
        .order_by(Document.created_at.desc())
    )
    return list(db.execute(stmt).scalars().all())


def get_authorized_document(
    db: Session,
    document_id: uuid.UUID,
    *,
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Document:
    set_tenant_context(db, actor.organization_id)
    stmt = select(Document).where(
        Document.id == document_id,
        authorized_read_filter(actor),
    )
    document = db.execute(stmt).scalar_one_or_none()
    if document is None:
        raise NotFoundError("Document not found.")

    actor_org_id = actor.organization_id
    record_audit_event(
        db,
        action="document.access",
        status="success",
        organization_id=actor_org_id,
        user_id=actor.id,
        resource_type="document",
        resource_id=str(document.id),
        ip_address=ip_address,
        user_agent=user_agent,
        commit=True,
    )

    set_tenant_context(db, actor_org_id)
    return db.execute(
        select(Document).where(
            Document.id == document_id,
            Document.organization_id == actor_org_id,
        )
    ).scalar_one()


def update_document(
    db: Session,
    document_id: uuid.UUID,
    payload: DocumentUpdateRequest,
    *,
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Document:
    set_tenant_context(db, actor.organization_id)
    document = db.execute(
        select(Document).where(
            Document.id == document_id,
            Document.organization_id == actor.organization_id,
        )
    ).scalar_one_or_none()
    if document is None or not _user_can_manage_document(db, actor, document):
        raise NotFoundError("Document not found.")

    updated_fields: list[str] = []
    if payload.title is not None:
        document.title = payload.title
        updated_fields.append("title")
    if payload.access_scope is not None and payload.access_scope != document.access_scope:
        if "documents:manage_permissions" not in actor.permission_codes:
            raise ForbiddenError(
                "You do not have permission to change a document's access scope."
            )
        document.access_scope = payload.access_scope
        updated_fields.append("access_scope")

    actor_org_id = actor.organization_id
    if updated_fields:
        record_audit_event(
            db,
            action="document.updated",
            status="success",
            organization_id=actor_org_id,
            user_id=actor.id,
            resource_type="document",
            resource_id=str(document.id),
            ip_address=ip_address,
            user_agent=user_agent,
            details={"updated_fields": updated_fields, "access_scope": document.access_scope},
        )
        db.commit()

    set_tenant_context(db, actor_org_id)
    return db.execute(
        select(Document).where(
            Document.id == document_id,
            Document.organization_id == actor_org_id,
        )
    ).scalar_one()


def delete_document(
    db: Session,
    document_id: uuid.UUID,
    *,
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    set_tenant_context(db, actor.organization_id)
    document = db.execute(
        select(Document).where(
            Document.id == document_id,
            Document.organization_id == actor.organization_id,
        )
    ).scalar_one_or_none()
    if document is None:
        raise NotFoundError("Document not found.")

    storage_key = document.storage_key
    db.delete(document)
    record_audit_event(
        db,
        action="document.deleted",
        status="success",
        organization_id=actor.organization_id,
        user_id=actor.id,
        resource_type="document",
        resource_id=str(document_id),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    delete_stored_file(storage_key)


def upload_and_process_pdf(
    db: Session,
    *,
    filename: str | None,
    content_type: str | None,
    data: bytes,
    title: str | None = None,
    access_scope: AccessScope = "restricted",
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[Document, int]:
    """Validate PDF, extract text with PyMuPDF, chunk, persist file + chunks atomically."""
    settings = get_settings()
    validate_pdf_upload(
        filename=filename,
        content_type=content_type,
        data=data,
        max_size_bytes=settings.max_upload_size_bytes,
    )

    pages, page_count = extract_pdf_pages(data)
    if not pages:
        raise ValidationDomainError(
            "No extractable text found in PDF (scanned image-only PDFs are not supported yet)."
        )

    chunks = chunk_pages(
        pages,
        chunk_size=settings.chunk_size_chars,
        chunk_overlap=settings.chunk_overlap_chars,
    )
    if not chunks:
        raise ValidationDomainError("Could not extract any text chunks from the PDF.")

    # Compute embeddings BEFORE touching disk or starting the DB transaction so any
    # model failure leaves zero orphaned files or partial records.
    vectors = generate_embeddings([chunk.content for chunk in chunks])
    if len(vectors) != len(chunks):
        raise RuntimeError("Embedding count does not match extracted chunk count.")

    safe_filename = sanitize_display_filename(filename)
    display_title = (title or safe_filename.rsplit(".", 1)[0]).strip()
    if len(display_title) < 2:
        display_title = safe_filename[:255]
    display_title = display_title[:255]

    actor_org_id = actor.organization_id
    actor_id = actor.id
    doc_id = uuid.uuid4()
    storage_key = save_pdf_bytes(actor_org_id, doc_id, data)

    try:
        set_tenant_context(db, actor_org_id)
        document = Document(
            id=doc_id,
            organization_id=actor_org_id,
            uploaded_by_user_id=actor_id,
            title=display_title,
            filename=safe_filename,
            content_type="application/pdf",
            file_size_bytes=len(data),
            page_count=page_count,
            storage_key=storage_key,
            status="ready",
            access_scope=access_scope,
        )
        db.add(document)
        db.flush()

        # Grant uploader explicit read+manage so HR/Finance uploaders retain access.
        db.add(
            DocumentPermission(
                organization_id=actor_org_id,
                document_id=doc_id,
                user_id=actor_id,
                can_read=True,
                can_manage=True,
                granted_by_user_id=actor_id,
            )
        )

        db.add_all(
            [
                DocumentChunk(
                    organization_id=actor_org_id,
                    document_id=doc_id,
                    chunk_index=chunk.chunk_index,
                    page_number=chunk.page_number,
                    content=chunk.content,
                    char_count=chunk.char_count,
                    embedding=vector,
                    embedding_model=settings.embedding_model_name,
                )
                for chunk, vector in zip(chunks, vectors, strict=True)
            ]
        )

        record_audit_event(
            db,
            action="document.uploaded",
            status="success",
            organization_id=actor_org_id,
            user_id=actor_id,
            resource_type="document",
            resource_id=str(doc_id),
            ip_address=ip_address,
            user_agent=user_agent,
            details={
                "filename": safe_filename,
                "access_scope": access_scope,
                "page_count": page_count,
                "chunk_count": len(chunks),
                "embedded_count": len(vectors),
                "embedding_model": settings.embedding_model_name,
                "file_size_bytes": len(data),
            },
        )
        db.commit()
    except Exception:
        db.rollback()
        delete_stored_file(storage_key)
        raise

    set_tenant_context(db, actor_org_id)
    loaded = db.execute(
        select(Document).where(Document.id == doc_id, Document.organization_id == actor_org_id)
    ).scalar_one()
    return loaded, len(chunks)


def list_document_chunks(
    db: Session,
    document_id: uuid.UUID,
    *,
    actor: User,
) -> list[DocumentChunk]:
    """Return extracted chunks for a document only if authorized (SQL + RLS enforced)."""
    set_tenant_context(db, actor.organization_id)
    authorized_doc = db.execute(
        select(Document.id).where(
            Document.id == document_id,
            authorized_read_filter(actor),
        )
    ).scalar_one_or_none()
    if authorized_doc is None:
        raise NotFoundError("Document not found.")

    return list(
        db.execute(
            select(DocumentChunk)
            .where(
                DocumentChunk.document_id == document_id,
                DocumentChunk.organization_id == actor.organization_id,
            )
            .order_by(DocumentChunk.chunk_index.asc())
        )
        .scalars()
        .all()
    )


def backfill_missing_embeddings(db: Session, *, organization_id: uuid.UUID) -> int:
    """Generate and persist embeddings for any chunks in an organization missing vectors."""
    settings = get_settings()
    set_tenant_context(db, organization_id)
    pending = list(
        db.execute(
            select(DocumentChunk)
            .where(
                DocumentChunk.organization_id == organization_id,
                DocumentChunk.embedding.is_(None),
            )
            .order_by(DocumentChunk.document_id.asc(), DocumentChunk.chunk_index.asc())
        )
        .scalars()
        .all()
    )
    if not pending:
        return 0

    vectors = generate_embeddings([chunk.content for chunk in pending])
    for chunk, vector in zip(pending, vectors, strict=True):
        chunk.embedding = vector
        chunk.embedding_model = settings.embedding_model_name

    db.commit()
    return len(pending)


def list_document_permissions(
    db: Session,
    document_id: uuid.UUID,
    *,
    actor: User,
) -> list[DocumentPermission]:
    set_tenant_context(db, actor.organization_id)
    doc_exists = db.execute(
        select(Document.id).where(
            Document.id == document_id,
            Document.organization_id == actor.organization_id,
        )
    ).scalar_one_or_none()
    if doc_exists is None:
        raise NotFoundError("Document not found.")

    return list(
        db.execute(
            select(DocumentPermission)
            .where(
                DocumentPermission.document_id == document_id,
                DocumentPermission.organization_id == actor.organization_id,
            )
            .order_by(DocumentPermission.created_at.asc())
        )
        .scalars()
        .all()
    )


def replace_document_permissions(
    db: Session,
    document_id: uuid.UUID,
    payload: DocumentPermissionsUpdateRequest,
    *,
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> list[DocumentPermission]:
    set_tenant_context(db, actor.organization_id)
    doc_exists = db.execute(
        select(Document.id).where(
            Document.id == document_id,
            Document.organization_id == actor.organization_id,
        )
    ).scalar_one_or_none()
    if doc_exists is None:
        raise NotFoundError("Document not found.")

    seen_roles: set[uuid.UUID] = set()
    seen_users: set[uuid.UUID] = set()
    role_ids: set[uuid.UUID] = set()
    user_ids: set[uuid.UUID] = set()

    for grant in payload.grants:
        if grant.role_id is not None:
            if grant.role_id in seen_roles:
                raise ValidationDomainError("Duplicate role_id in document permission grants.")
            seen_roles.add(grant.role_id)
            role_ids.add(grant.role_id)
        if grant.user_id is not None:
            if grant.user_id in seen_users:
                raise ValidationDomainError("Duplicate user_id in document permission grants.")
            seen_users.add(grant.user_id)
            user_ids.add(grant.user_id)

    if role_ids:
        valid_roles = set(
            db.execute(
                select(Role.id).where(
                    Role.organization_id == actor.organization_id,
                    Role.id.in_(role_ids),
                )
            )
            .scalars()
            .all()
        )
        if valid_roles != role_ids:
            raise ValidationDomainError("One or more role IDs do not belong to your organization.")

    if user_ids:
        valid_users = set(
            db.execute(
                select(User.id).where(
                    User.organization_id == actor.organization_id,
                    User.id.in_(user_ids),
                )
            )
            .scalars()
            .all()
        )
        if valid_users != user_ids:
            raise ValidationDomainError("One or more user IDs do not belong to your organization.")

    db.execute(
        delete(DocumentPermission).where(
            DocumentPermission.document_id == document_id,
            DocumentPermission.organization_id == actor.organization_id,
        )
    )
    for grant in payload.grants:
        db.add(
            DocumentPermission(
                organization_id=actor.organization_id,
                document_id=document_id,
                role_id=grant.role_id,
                user_id=grant.user_id,
                can_read=grant.can_read or grant.can_manage,
                can_manage=grant.can_manage,
                granted_by_user_id=actor.id,
            )
        )

    actor_org_id = actor.organization_id
    record_audit_event(
        db,
        action="document.permissions_updated",
        status="success",
        organization_id=actor_org_id,
        user_id=actor.id,
        resource_type="document",
        resource_id=str(document_id),
        ip_address=ip_address,
        user_agent=user_agent,
        details={"role_grants": len(role_ids), "user_grants": len(user_ids)},
    )
    db.commit()

    set_tenant_context(db, actor_org_id)
    return list(
        db.execute(
            select(DocumentPermission)
            .where(
                DocumentPermission.document_id == document_id,
                DocumentPermission.organization_id == actor_org_id,
            )
            .order_by(DocumentPermission.created_at.asc())
        )
        .scalars()
        .all()
    )
