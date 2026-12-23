from collections.abc import Generator
import logging
import uuid

from sqlalchemy import MetaData, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Consistent constraint/index naming makes Alembic migrations deterministic and reversible.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

TENANT_SETTING_NAME = "app.current_org_id"


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


settings = get_settings()

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    connect_args={"connect_timeout": settings.db_connect_timeout},
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
    class_=Session,
)


def set_tenant_context(db: Session, organization_id: uuid.UUID) -> None:
    """Bind the current PostgreSQL transaction to a single tenant organization ID.

    Uses ``set_config(..., is_local=true)`` so tenant context is automatically cleared
    when the transaction ends and can never leak across pooled connections.
    """
    db.execute(
        text("SELECT set_config(:key, :val, true)"),
        {"key": TENANT_SETTING_NAME, "val": str(organization_id)},
    )


def clear_tenant_context(db: Session) -> None:
    """Clear the transaction-local tenant context so RLS fails closed (0 rows)."""
    db.execute(
        text("SELECT set_config(:key, '', true)"),
        {"key": TENANT_SETTING_NAME},
    )


def get_db() -> Generator[Session, None, None]:
    """Provide a transactional database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_database_connection() -> bool:
    """Return True if the database responds to a lightweight ping, else False."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError as exc:
        logger.warning("Database connectivity check failed (%s).", type(exc).__name__)
        return False


def test_database_connection() -> None:
    """Run a manual connectivity check for local CLI troubleshooting."""
    if check_database_connection():
        print("Database connected successfully!")
    else:
        print("Database connection failed. Check DATABASE_URL and ensure PostgreSQL is running.")
