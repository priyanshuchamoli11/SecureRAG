"""phase3 document chunks and page count

Revision ID: c9f2a4b8e112
Revises: b7e4c1d2f901
Create Date: 2026-12-23 16:52:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "c9f2a4b8e112"
down_revision: Union[str, Sequence[str], None] = "b7e4c1d2f901"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _current_org_expr() -> str:
    return "NULLIF(current_setting('app.current_org_id', true), '')::uuid"


def upgrade() -> None:
    """Add documents.page_count and RLS-protected document_chunks table."""
    op.add_column("documents", sa.Column("page_count", sa.Integer(), nullable=True))

    op.create_table(
        "document_chunks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("chunk_index >= 0", name="ck_document_chunks_chunk_index_non_negative"),
        sa.CheckConstraint("page_number >= 1", name="ck_document_chunks_page_number_positive"),
        sa.CheckConstraint("char_count >= 1", name="ck_document_chunks_char_count_positive"),
        sa.ForeignKeyConstraint(
            ["document_id", "organization_id"],
            ["documents.id", "documents.organization_id"],
            name="fk_document_chunks_document_org",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_document_chunks_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_chunks")),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_document_chunks_doc_chunk_index"),
    )
    op.create_index(
        op.f("ix_document_chunks_document_id"),
        "document_chunks",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_document_chunks_organization_id"),
        "document_chunks",
        ["organization_id"],
        unique=False,
    )

    expr = _current_org_expr()
    op.execute("ALTER TABLE public.document_chunks ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.document_chunks FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY document_chunks_tenant_isolation ON public.document_chunks
            USING (organization_id = {expr})
            WITH CHECK (organization_id = {expr})
        """
    )


def downgrade() -> None:
    """Remove document_chunks table and documents.page_count."""
    op.execute("DROP POLICY IF EXISTS document_chunks_tenant_isolation ON public.document_chunks")
    op.execute("ALTER TABLE public.document_chunks NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.document_chunks DISABLE ROW LEVEL SECURITY")

    op.drop_index(op.f("ix_document_chunks_organization_id"), table_name="document_chunks")
    op.drop_index(op.f("ix_document_chunks_document_id"), table_name="document_chunks")
    op.drop_table("document_chunks")

    op.drop_column("documents", "page_count")
