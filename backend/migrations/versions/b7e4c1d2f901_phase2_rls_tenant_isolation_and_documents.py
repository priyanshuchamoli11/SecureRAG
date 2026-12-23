"""phase2 rls tenant isolation and documents

Revision ID: b7e4c1d2f901
Revises: 9301790b22b6
Create Date: 2026-12-23 16:25:00.000000

"""
from typing import Sequence, Union
import uuid

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "b7e4c1d2f901"
down_revision: Union[str, Sequence[str], None] = "9301790b22b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULT_PERMISSIONS = (
    ("org:manage", "Manage organization settings"),
    ("users:manage", "Create, update, and deactivate users in the organization"),
    ("roles:manage", "Manage roles and role permissions in the organization"),
    ("audit:read", "View organization audit logs"),
    ("documents:upload", "Upload documents to the organization"),
    ("documents:read", "Read authorized documents"),
    ("documents:manage_permissions", "Manage document-level permissions"),
    ("chat:query", "Ask questions via permission-aware RAG"),
)

TENANT_SCOPED_TABLES = (
    "users",
    "roles",
    "user_roles",
    "audit_logs",
    "documents",
    "document_permissions",
)


def _current_org_expr() -> str:
    return "NULLIF(current_setting('app.current_org_id', true), '')::uuid"


def upgrade() -> None:
    """Apply Phase 2 multi-tenant integrity constraints, document permissions schema, and RLS."""
    # 1. Seed default permission catalog so runtime non-superuser role only needs SELECT.
    conn = op.get_bind()
    for code, description in DEFAULT_PERMISSIONS:
        conn.execute(
            sa.text(
                """
                INSERT INTO permissions (id, code, description)
                VALUES (:id, :code, :description)
                ON CONFLICT (code) DO NOTHING
                """
            ),
            {"id": str(uuid.uuid4()), "code": code, "description": description},
        )

    # 2. Composite unique keys required for same-tenant composite foreign keys.
    op.create_unique_constraint("uq_users_id_organization_id", "users", ["id", "organization_id"])
    op.create_unique_constraint("uq_roles_id_organization_id", "roles", ["id", "organization_id"])

    # 3. Add organization_id + composite foreign keys to user_roles to prevent cross-tenant assignments.
    op.add_column("user_roles", sa.Column("organization_id", sa.UUID(), nullable=True))
    op.execute(
        """
        UPDATE user_roles ur
        SET organization_id = u.organization_id
        FROM users u
        WHERE u.id = ur.user_id
        """
    )
    op.alter_column("user_roles", "organization_id", nullable=False)
    op.create_index(op.f("ix_user_roles_organization_id"), "user_roles", ["organization_id"], unique=False)
    op.drop_constraint("fk_user_roles_user_id_users", "user_roles", type_="foreignkey")
    op.drop_constraint("fk_user_roles_role_id_roles", "user_roles", type_="foreignkey")
    op.create_foreign_key(
        "fk_user_roles_organization_id_organizations",
        "user_roles",
        "organizations",
        ["organization_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_user_roles_user_org",
        "user_roles",
        "users",
        ["user_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_user_roles_role_org",
        "user_roles",
        "roles",
        ["role_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="CASCADE",
    )

    # 4. Create documents table (metadata + access scope; PDF ingestion arrives in Phase 3).
    op.create_table(
        "documents",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("uploaded_by_user_id", sa.UUID(), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=120), server_default="application/pdf", nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("storage_key", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=30), server_default="pending", nullable=False),
        sa.Column("access_scope", sa.String(length=20), server_default="restricted", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("access_scope IN ('org', 'restricted')", name="ck_documents_access_scope_valid"),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'ready', 'failed')",
            name="ck_documents_status_valid",
        ),
        sa.CheckConstraint("file_size_bytes >= 0", name="ck_documents_file_size_non_negative"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_documents_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by_user_id"],
            ["users.id"],
            name=op.f("fk_documents_uploaded_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_documents")),
        sa.UniqueConstraint("id", "organization_id", name="uq_documents_id_organization_id"),
    )
    op.create_index(op.f("ix_documents_organization_id"), "documents", ["organization_id"], unique=False)
    op.create_index(
        op.f("ix_documents_uploaded_by_user_id"),
        "documents",
        ["uploaded_by_user_id"],
        unique=False,
    )

    # 5. Create document_permissions table with composite same-tenant foreign keys.
    op.create_table(
        "document_permissions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("role_id", sa.UUID(), nullable=True),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("can_read", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("can_manage", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("granted_by_user_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "(role_id IS NOT NULL) <> (user_id IS NOT NULL)",
            name="ck_document_permissions_exactly_one_grantee",
        ),
        sa.ForeignKeyConstraint(
            ["document_id", "organization_id"],
            ["documents.id", "documents.organization_id"],
            name="fk_doc_perms_document_org",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["granted_by_user_id"],
            ["users.id"],
            name=op.f("fk_document_permissions_granted_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_document_permissions_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["role_id", "organization_id"],
            ["roles.id", "roles.organization_id"],
            name="fk_doc_perms_role_org",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_doc_perms_user_org",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_permissions")),
    )
    op.create_index(
        op.f("ix_document_permissions_document_id"),
        "document_permissions",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_document_permissions_organization_id"),
        "document_permissions",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_document_permissions_role_id"),
        "document_permissions",
        ["role_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_document_permissions_user_id"),
        "document_permissions",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "uq_document_permissions_doc_role",
        "document_permissions",
        ["document_id", "role_id"],
        unique=True,
        postgresql_where=sa.text("role_id IS NOT NULL"),
    )
    op.create_index(
        "uq_document_permissions_doc_user",
        "document_permissions",
        ["document_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )

    # 6. Narrow SECURITY DEFINER helper functions for pre-tenant auth bootstrap.
    # These avoid any global bypass GUC in RLS policies and return minimal non-sensitive data.
    # Note: Migration owner role must be SUPERUSER or hold BYPASSRLS because FORCE RLS is enabled.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.app_org_slug_exists(p_slug text)
        RETURNS boolean
        LANGUAGE sql
        SECURITY DEFINER
        STABLE
        SET search_path = pg_catalog, public
        AS $$
            SELECT EXISTS (SELECT 1 FROM public.organizations WHERE slug = lower(trim(p_slug)));
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.app_user_email_exists(p_email text)
        RETURNS boolean
        LANGUAGE sql
        SECURITY DEFINER
        STABLE
        SET search_path = pg_catalog, public
        AS $$
            SELECT EXISTS (SELECT 1 FROM public.users WHERE email = lower(trim(p_email)));
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.app_resolve_user_org_by_email(p_email text)
        RETURNS TABLE(user_id uuid, organization_id uuid)
        LANGUAGE sql
        SECURITY DEFINER
        STABLE
        SET search_path = pg_catalog, public
        AS $$
            SELECT id, organization_id
            FROM public.users
            WHERE email = lower(trim(p_email))
            LIMIT 1;
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.app_record_unscoped_login_failure(
            p_id uuid,
            p_ip_address text,
            p_user_agent text,
            p_details jsonb
        )
        RETURNS uuid
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            INSERT INTO public.audit_logs (
                id, organization_id, user_id, action, resource_type, resource_id,
                status, ip_address, user_agent, details
            )
            VALUES (
                p_id, NULL, NULL, 'auth.login_failure', 'user', NULL,
                'failure', left(p_ip_address, 45), left(p_user_agent, 255), p_details
            )
            RETURNING id;
        $$;
        """
    )

    # 7. Enable and FORCE Row-Level Security on all tenant-owned tables (fail-closed).
    expr = _current_org_expr()

    op.execute("ALTER TABLE public.organizations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.organizations FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY organizations_tenant_isolation ON public.organizations
            USING (id = {expr})
            WITH CHECK (id = {expr})
        """
    )

    for table in TENANT_SCOPED_TABLES:
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {table}_tenant_isolation ON public.{table}
                USING (organization_id = {expr})
                WITH CHECK (organization_id = {expr})
            """
        )

    op.execute("ALTER TABLE public.role_permissions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.role_permissions FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY role_permissions_tenant_isolation ON public.role_permissions
            USING (
                EXISTS (
                    SELECT 1 FROM public.roles r
                    WHERE r.id = role_permissions.role_id
                      AND r.organization_id = {expr}
                )
            )
            WITH CHECK (
                EXISTS (
                    SELECT 1 FROM public.roles r
                    WHERE r.id = role_permissions.role_id
                      AND r.organization_id = {expr}
                )
            )
        """
    )


def downgrade() -> None:
    """Revert Phase 2 RLS policies, helper functions, document tables, and composite FKs."""
    op.execute("DROP POLICY IF EXISTS role_permissions_tenant_isolation ON public.role_permissions")
    op.execute("ALTER TABLE public.role_permissions NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.role_permissions DISABLE ROW LEVEL SECURITY")

    for table in reversed(TENANT_SCOPED_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON public.{table}")
        op.execute(f"ALTER TABLE public.{table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY")

    op.execute("DROP POLICY IF EXISTS organizations_tenant_isolation ON public.organizations")
    op.execute("ALTER TABLE public.organizations NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.organizations DISABLE ROW LEVEL SECURITY")

    op.execute(
        "DROP FUNCTION IF EXISTS public.app_record_unscoped_login_failure(uuid, text, text, jsonb)"
    )
    op.execute("DROP FUNCTION IF EXISTS public.app_resolve_user_org_by_email(text)")
    op.execute("DROP FUNCTION IF EXISTS public.app_user_email_exists(text)")
    op.execute("DROP FUNCTION IF EXISTS public.app_org_slug_exists(text)")

    op.drop_index("uq_document_permissions_doc_user", table_name="document_permissions")
    op.drop_index("uq_document_permissions_doc_role", table_name="document_permissions")
    op.drop_index(op.f("ix_document_permissions_user_id"), table_name="document_permissions")
    op.drop_index(op.f("ix_document_permissions_role_id"), table_name="document_permissions")
    op.drop_index(op.f("ix_document_permissions_organization_id"), table_name="document_permissions")
    op.drop_index(op.f("ix_document_permissions_document_id"), table_name="document_permissions")
    op.drop_table("document_permissions")

    op.drop_index(op.f("ix_documents_uploaded_by_user_id"), table_name="documents")
    op.drop_index(op.f("ix_documents_organization_id"), table_name="documents")
    op.drop_table("documents")

    op.drop_constraint("fk_user_roles_role_org", "user_roles", type_="foreignkey")
    op.drop_constraint("fk_user_roles_user_org", "user_roles", type_="foreignkey")
    op.drop_constraint("fk_user_roles_organization_id_organizations", "user_roles", type_="foreignkey")
    op.create_foreign_key(
        "fk_user_roles_user_id_users",
        "user_roles",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_user_roles_role_id_roles",
        "user_roles",
        "roles",
        ["role_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_index(op.f("ix_user_roles_organization_id"), table_name="user_roles")
    op.drop_column("user_roles", "organization_id")

    op.drop_constraint("uq_roles_id_organization_id", "roles", type_="unique")
    op.drop_constraint("uq_users_id_organization_id", "users", type_="unique")
