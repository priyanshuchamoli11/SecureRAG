from datetime import datetime
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Document(Base):
    """Tenant-owned document metadata and access scope.

    PDF upload, PyMuPDF extraction, and chunking/embeddings are added in Phases 3–4.
    """

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_documents_id_organization_id"),
        CheckConstraint(
            "access_scope IN ('org', 'restricted')",
            name="access_scope_valid",
        ),
        CheckConstraint(
            "status IN ('pending', 'processing', 'ready', 'failed')",
            name="status_valid",
        ),
        CheckConstraint("file_size_bytes >= 0", name="file_size_non_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
        default="application/pdf",
        server_default="application/pdf",
    )
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    storage_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="pending",
        server_default="pending",
    )
    # 'org' = readable by any authenticated user in the org with documents:read.
    # 'restricted' = readable only via explicit document_permissions grant (or document permission managers).
    access_scope: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="restricted",
        server_default="restricted",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    permissions: Mapped[list["DocumentPermission"]] = relationship(
        back_populates="document",
        primaryjoin=(
            "and_(Document.id == DocumentPermission.document_id, "
            "Document.organization_id == DocumentPermission.organization_id)"
        ),
        foreign_keys="[DocumentPermission.document_id, DocumentPermission.organization_id]",
        cascade="all, delete-orphan",
    )
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document",
        primaryjoin=(
            "and_(Document.id == DocumentChunk.document_id, "
            "Document.organization_id == DocumentChunk.organization_id)"
        ),
        foreign_keys="[DocumentChunk.document_id, DocumentChunk.organization_id]",
        cascade="all, delete-orphan",
    )


class DocumentChunk(Base):
    """Extracted text chunk with source page number and pgvector embedding."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_document_chunks_doc_chunk_index"),
        CheckConstraint("chunk_index >= 0", name="chunk_index_non_negative"),
        CheckConstraint("page_number >= 1", name="page_number_positive"),
        CheckConstraint("char_count >= 1", name="char_count_positive"),
        ForeignKeyConstraint(
            ["document_id", "organization_id"],
            ["documents.id", "documents.organization_id"],
            name="fk_document_chunks_document_org",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(384), nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(150), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    document: Mapped["Document"] = relationship(
        back_populates="chunks",
        primaryjoin=(
            "and_(Document.id == DocumentChunk.document_id, "
            "Document.organization_id == DocumentChunk.organization_id)"
        ),
        foreign_keys="[DocumentChunk.document_id, DocumentChunk.organization_id]",
    )


class DocumentPermission(Base):
    """Explicit role-level or user-level permission grant on a tenant document.

    Composite foreign keys enforce at the database layer that the document, role,
    and user all belong to the exact same organization.
    """

    __tablename__ = "document_permissions"
    __table_args__ = (
        CheckConstraint(
            "(role_id IS NOT NULL) <> (user_id IS NOT NULL)",
            name="exactly_one_grantee",
        ),
        ForeignKeyConstraint(
            ["document_id", "organization_id"],
            ["documents.id", "documents.organization_id"],
            name="fk_doc_perms_document_org",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["role_id", "organization_id"],
            ["roles.id", "roles.organization_id"],
            name="fk_doc_perms_role_org",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["user_id", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_doc_perms_user_org",
            ondelete="CASCADE",
        ),
        Index(
            "uq_document_permissions_doc_role",
            "document_id",
            "role_id",
            unique=True,
            postgresql_where=text("role_id IS NOT NULL"),
        ),
        Index(
            "uq_document_permissions_doc_user",
            "document_id",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    role_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    can_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    can_manage: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    granted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    document: Mapped["Document"] = relationship(
        back_populates="permissions",
        primaryjoin=(
            "and_(Document.id == DocumentPermission.document_id, "
            "Document.organization_id == DocumentPermission.organization_id)"
        ),
        foreign_keys="[DocumentPermission.document_id, DocumentPermission.organization_id]",
    )
