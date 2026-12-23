r"""Create/update the least-privilege PostgreSQL runtime role for SecureRAG RLS.

Usage (from backend/):
    .\.venv\Scripts\python.exe scripts\setup_db_roles.py

Reads MIGRATION_DATABASE_URL (or DATABASE_URL) as the privileged admin connection,
and derives the app role username/password from DATABASE_URL (or APP_DB_ROLE/APP_DB_PASSWORD).
Never prints credentials.
"""

import os
import re
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import get_settings

ROLE_NAME_PATTERN = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def main() -> int:
    settings = get_settings()
    admin_url = make_url(settings.effective_migration_database_url)
    app_url = make_url(settings.database_url)

    role_name = os.getenv("APP_DB_ROLE", "securerag_app").strip()
    role_password = os.getenv("APP_DB_PASSWORD") or (
        app_url.password if app_url.username == role_name else None
    )

    if not ROLE_NAME_PATTERN.match(role_name):
        print(f"Invalid role name: {role_name!r}", file=sys.stderr)
        return 1
    if role_name == "postgres":
        print("Refusing to configure 'postgres' as the non-superuser app role.", file=sys.stderr)
        return 1
    if not role_password:
        print(
            "APP_DB_PASSWORD env var is required (or set DATABASE_URL to use the target role).",
            file=sys.stderr,
        )
        return 1

    db_name = admin_url.database
    if not db_name or not ROLE_NAME_PATTERN.match(db_name):
        print(f"Invalid database name: {db_name!r}", file=sys.stderr)
        return 1

    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            # Verify password literal escaping safely via quote_literal() inside PostgreSQL.
            exists = conn.execute(
                text("SELECT 1 FROM pg_roles WHERE rolname = :r"),
                {"r": role_name},
            ).scalar_one_or_none()
            quoted_pw = conn.execute(
                text("SELECT quote_literal(:pw)"),
                {"pw": role_password},
            ).scalar_one()

            if exists:
                conn.execute(
                    text(
                        f'ALTER ROLE "{role_name}" WITH LOGIN NOSUPERUSER NOCREATEDB '
                        f"NOCREATEROLE NOBYPASSRLS NOREPLICATION INHERIT PASSWORD {quoted_pw}"
                    )
                )
                print(f"Updated existing role '{role_name}' with least-privilege flags.")
            else:
                conn.execute(
                    text(
                        f'CREATE ROLE "{role_name}" WITH LOGIN NOSUPERUSER NOCREATEDB '
                        f"NOCREATEROLE NOBYPASSRLS NOREPLICATION INHERIT PASSWORD {quoted_pw}"
                    )
                )
                print(f"Created non-superuser role '{role_name}'.")

            conn.execute(text(f'GRANT CONNECT ON DATABASE "{db_name}" TO "{role_name}"'))
            conn.execute(text(f'GRANT USAGE ON SCHEMA public TO "{role_name}"'))
            conn.execute(text(f'REVOKE CREATE ON SCHEMA public FROM "{role_name}"'))
            conn.execute(
                text(
                    f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{role_name}"'
                )
            )
            conn.execute(
                text(
                    f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "{role_name}"'
                )
            )
            conn.execute(
                text(
                    f'GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO "{role_name}"'
                )
            )
            # Ensure future Alembic migrations grant DML automatically to the runtime role.
            conn.execute(
                text(
                    f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                    f'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "{role_name}"'
                )
            )
            conn.execute(
                text(
                    f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                    f'GRANT USAGE, SELECT ON SEQUENCES TO "{role_name}"'
                )
            )
            conn.execute(
                text(
                    f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
                    f'GRANT EXECUTE ON FUNCTIONS TO "{role_name}"'
                )
            )
            # Keep alembic_version and global permissions catalog read-only for the runtime role.
            for ro_table in ("alembic_version", "permissions"):
                exists_tbl = conn.execute(
                    text("SELECT to_regclass(:tbl) IS NOT NULL"),
                    {"tbl": f"public.{ro_table}"},
                ).scalar_one()
                if exists_tbl:
                    conn.execute(
                        text(
                            f'REVOKE INSERT, UPDATE, DELETE ON TABLE public.{ro_table} '
                            f'FROM "{role_name}"'
                        )
                    )

            flags = conn.execute(
                text(
                    "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole "
                    "FROM pg_roles WHERE rolname = :r"
                ),
                {"r": role_name},
            ).fetchone()
            print(
                f"Role '{role_name}' flags: superuser={flags[0]}, bypassrls={flags[1]}, "
                f"createdb={flags[2]}, createrole={flags[3]}"
            )
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
