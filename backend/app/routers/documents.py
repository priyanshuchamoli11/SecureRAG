import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.dependencies import require_permission
from app.database import get_db
from app.models.user import User
from app.routers.helpers import client_ip, user_agent
from app.schemas.document import (
    AccessScope,
    DocumentChunkResponse,
    DocumentCreateRequest,
    DocumentPermissionResponse,
    DocumentPermissionsUpdateRequest,
    DocumentResponse,
    DocumentSearchRequest,
    DocumentSearchResponse,
    DocumentSearchResult,
    DocumentUpdateRequest,
    DocumentUploadResponse,
)
from app.services.document_service import (
    create_document,
    delete_document,
    get_authorized_document,
    list_authorized_documents,
    list_document_chunks,
    list_document_permissions,
    replace_document_permissions,
    update_document,
    upload_and_process_pdf,
)
from app.services.errors import ForbiddenError, NotFoundError, ValidationDomainError
from app.services.retrieval_service import search_authorized_chunks

router = APIRouter(prefix="/api/v1/documents", tags=["Documents"])


@router.get("", response_model=list[DocumentResponse])
def list_documents_endpoint(
    current_user: User = Depends(require_permission("documents:read")),
    db: Session = Depends(get_db),
) -> list[DocumentResponse]:
    """List documents the authenticated user is authorized to read (enforced in SQL + RLS)."""
    docs = list_authorized_documents(db, actor=current_user)
    return [DocumentResponse.model_validate(doc) for doc in docs]


@router.post("", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
def create_document_endpoint(
    payload: DocumentCreateRequest,
    request: Request,
    current_user: User = Depends(require_permission("documents:upload")),
    db: Session = Depends(get_db),
) -> DocumentResponse:
    """Register document metadata in the caller's org (PDF file upload arrives in Phase 3)."""
    doc = create_document(
        db,
        payload,
        actor=current_user,
        ip_address=client_ip(request),
        user_agent=user_agent(request),
    )
    return DocumentResponse.model_validate(doc)


@router.post("/upload", response_model=DocumentUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_document_endpoint(
    request: Request,
    file: UploadFile = File(...),
    title: str | None = Form(default=None, max_length=255),
    access_scope: AccessScope = Form(default="restricted"),
    current_user: User = Depends(require_permission("documents:upload")),
    db: Session = Depends(get_db),
) -> DocumentUploadResponse:
    """Upload a PDF, extract text with PyMuPDF, chunk it, and store under tenant RLS."""
    max_bytes = get_settings().max_upload_size_bytes
    buffer = bytearray()
    try:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            buffer.extend(chunk)
            if len(buffer) > max_bytes:
                max_mb = max_bytes // (1024 * 1024)
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"PDF exceeds the maximum allowed size of {max_mb} MB.",
                )
    finally:
        await file.close()

    try:
        doc, chunk_count = upload_and_process_pdf(
            db,
            filename=file.filename,
            content_type=file.content_type,
            data=bytes(buffer),
            title=title,
            access_scope=access_scope,
            actor=current_user,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except ValidationDomainError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return DocumentUploadResponse(
        document=DocumentResponse.model_validate(doc),
        chunk_count=chunk_count,
        embedded_count=chunk_count,
    )


@router.post("/search", response_model=DocumentSearchResponse)
def search_documents_endpoint(
    payload: DocumentSearchRequest,
    request: Request,
    current_user: User = Depends(require_permission("documents:read")),
    db: Session = Depends(get_db),
) -> DocumentSearchResponse:
    """Semantic vector search strictly scoped by tenant RLS and document permissions."""
    hits = search_authorized_chunks(
        db,
        query=payload.query,
        actor=current_user,
        top_k=payload.top_k,
        document_id=payload.document_id,
        min_similarity=payload.min_similarity,
        ip_address=client_ip(request),
        user_agent=user_agent(request),
    )
    items = [
        DocumentSearchResult(
            chunk_id=hit.chunk_id,
            document_id=hit.document_id,
            document_title=hit.document_title,
            filename=hit.filename,
            chunk_index=hit.chunk_index,
            page_number=hit.page_number,
            content=hit.content,
            similarity=hit.similarity,
        )
        for hit in hits
    ]
    return DocumentSearchResponse(results=items, result_count=len(items))


@router.get("/{document_id}/chunks", response_model=list[DocumentChunkResponse])
def list_document_chunks_endpoint(
    document_id: uuid.UUID,
    current_user: User = Depends(require_permission("documents:read")),
    db: Session = Depends(get_db),
) -> list[DocumentChunkResponse]:
    """List extracted text chunks for an authorized document (404 if unauthorized/cross-tenant)."""
    try:
        chunks = list_document_chunks(db, document_id, actor=current_user)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return [
        DocumentChunkResponse(
            id=c.id,
            document_id=c.document_id,
            chunk_index=c.chunk_index,
            page_number=c.page_number,
            content=c.content,
            char_count=c.char_count,
            embedding_model=c.embedding_model,
            has_embedding=c.embedding is not None,
            created_at=c.created_at,
        )
        for c in chunks
    ]


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document_endpoint(
    document_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_permission("documents:read")),
    db: Session = Depends(get_db),
) -> DocumentResponse:
    """Fetch document metadata if authorized (returns 404 for unauthorized or cross-tenant IDs)."""
    try:
        doc = get_authorized_document(
            db,
            document_id,
            actor=current_user,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return DocumentResponse.model_validate(doc)


@router.patch("/{document_id}", response_model=DocumentResponse)
def update_document_endpoint(
    document_id: uuid.UUID,
    payload: DocumentUpdateRequest,
    request: Request,
    current_user: User = Depends(require_permission("documents:read")),
    db: Session = Depends(get_db),
) -> DocumentResponse:
    """Update document metadata or access scope (requires manage permission on the document)."""
    try:
        doc = update_document(
            db,
            document_id,
            payload,
            actor=current_user,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ForbiddenError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return DocumentResponse.model_validate(doc)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document_endpoint(
    document_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_permission("documents:manage_permissions")),
    db: Session = Depends(get_db),
) -> Response:
    """Delete a document record from the caller's organization."""
    try:
        delete_document(
            db,
            document_id,
            actor=current_user,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{document_id}/permissions", response_model=list[DocumentPermissionResponse])
def list_document_permissions_endpoint(
    document_id: uuid.UUID,
    current_user: User = Depends(require_permission("documents:manage_permissions")),
    db: Session = Depends(get_db),
) -> list[DocumentPermissionResponse]:
    """List explicit role and user permissions on a document."""
    try:
        grants = list_document_permissions(db, document_id, actor=current_user)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return [DocumentPermissionResponse.model_validate(g) for g in grants]


@router.put("/{document_id}/permissions", response_model=list[DocumentPermissionResponse])
def replace_document_permissions_endpoint(
    document_id: uuid.UUID,
    payload: DocumentPermissionsUpdateRequest,
    request: Request,
    current_user: User = Depends(require_permission("documents:manage_permissions")),
    db: Session = Depends(get_db),
) -> list[DocumentPermissionResponse]:
    """Replace role and user permission grants on a document (same-tenant validated)."""
    try:
        grants = replace_document_permissions(
            db,
            document_id,
            payload,
            actor=current_user,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValidationDomainError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return [DocumentPermissionResponse.model_validate(g) for g in grants]
