r"""Backfill pgvector embeddings for existing document_chunks missing vectors.

Usage (from backend/):
    $env:PYTHONPATH="."
    .\.venv\Scripts\python.exe scripts\backfill_embeddings.py
"""

import sys

from sqlalchemy import create_engine, select

from app.core.config import get_settings
from app.database import SessionLocal
from app.models.organization import Organization
from app.services.document_service import backfill_missing_embeddings


def main() -> int:
    settings = get_settings()
    admin_engine = create_engine(settings.effective_migration_database_url, pool_pre_ping=True)
    try:
        with admin_engine.connect() as conn:
            org_ids = list(conn.execute(select(Organization.id)).scalars().all())
    finally:
        admin_engine.dispose()

    total_updated = 0
    with SessionLocal() as db:
        for org_id in org_ids:
            count = backfill_missing_embeddings(db, organization_id=org_id)
            if count:
                print(f"Organization {org_id}: embedded {count} chunk(s).")
            total_updated += count

    print(f"Done. Total chunks embedded: {total_updated}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
