"""phase4 pgvector embeddings and hnsw index

Revision ID: d4a8f1c9e203
Revises: c9f2a4b8e112
Create Date: 2026-12-28 22:50:00.000000

"""
from typing import Sequence, Union

from alembic import op
from pgvector.sqlalchemy import Vector
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "d4a8f1c9e203"
down_revision: Union[str, Sequence[str], None] = "c9f2a4b8e112"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EMBEDDING_DIM = 384


def upgrade() -> None:
    """Ensure pgvector extension exists and add embedding column + HNSW cosine index."""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.add_column("document_chunks", sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=True))
    op.add_column("document_chunks", sa.Column("embedding_model", sa.String(length=150), nullable=True))
    op.execute(
        """
        CREATE INDEX ix_document_chunks_embedding_hnsw
        ON public.document_chunks
        USING hnsw (embedding vector_cosine_ops)
        """
    )


def downgrade() -> None:
    """Drop HNSW index and embedding columns from document_chunks."""
    op.execute("DROP INDEX IF EXISTS public.ix_document_chunks_embedding_hnsw")
    op.drop_column("document_chunks", "embedding_model")
    op.drop_column("document_chunks", "embedding")
