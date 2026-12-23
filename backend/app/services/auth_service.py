import re
import uuid

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.security import hash_password, verify_dummy_password, verify_password
from app.database import set_tenant_context
from app.models.organization import Organization
from app.models.role import Permission, Role, UserRole
from app.models.user import User
from app.schemas.auth import (
    LoginRequest,
    OrganizationRegisterRequest,
    UserRegisterRequest,
)
from app.services.audit_service import record_audit_event, record_unscoped_login_failure
from app.services.errors import AuthenticationError, ConflictError

__all__ = [
    "AuthenticationError",
    "ConflictError",
    "DEFAULT_PERMISSIONS",
    "DEFAULT_ROLE_PERMISSIONS",
    "authenticate_user",
    "ensure_default_permissions",
    "register_organization",
    "register_user_in_organization",
]

DEFAULT_PERMISSIONS: dict[str, str] = {
    "org:manage": "Manage organization settings",
    "users:manage": "Create, update, and deactivate users in the organization",
    "roles:manage": "Manage roles and role permissions in the organization",
    "audit:read": "View organization audit logs",
    "documents:upload": "Upload documents to the organization",
    "documents:read": "Read authorized documents",
    "documents:manage_permissions": "Manage document-level permissions",
    "chat:query": "Ask questions via permission-aware RAG",
}

DEFAULT_ROLE_PERMISSIONS: dict[str, tuple[str, list[str]]] = {
    "Organization Admin": (
        "Full administrative access within the organization",
        list(DEFAULT_PERMISSIONS.keys()),
    ),
    "HR": ("Human Resources department access", ["documents:upload", "documents:read", "chat:query"]),
    "Finance": (
        "Finance department access",
        ["documents:upload", "documents:read", "chat:query"],
    ),
    "Employee": ("Standard employee access", ["documents:read", "chat:query"]),
}


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    if len(slug) >= 2:
        return slug[:100]
    if slug:
        return f"org-{slug}"
    return f"org-{uuid.uuid4().hex[:8]}"


def _org_slug_exists(db: Session, slug: str) -> bool:
    return bool(
        db.execute(
            text("SELECT public.app_org_slug_exists(:slug)"),
            {"slug": slug},
        ).scalar_one()
    )


def _user_email_exists(db: Session, email: str) -> bool:
    return bool(
        db.execute(
            text("SELECT public.app_user_email_exists(:email)"),
            {"email": email},
        ).scalar_one()
    )


def _resolve_user_org_by_email(db: Session, email: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    row = db.execute(
        text("SELECT user_id, organization_id FROM public.app_resolve_user_org_by_email(:email)"),
        {"email": email},
    ).fetchone()
    if row is None:
        return None
    return row[0], row[1]


def ensure_default_permissions(db: Session) -> dict[str, Permission]:
    """Load the global default permission catalog by code.

    Seeded via Alembic migration so the non-superuser runtime role only requires SELECT.
    """
    existing = db.execute(select(Permission)).scalars().all()
    by_code = {perm.code: perm for perm in existing}

    missing = [code for code in DEFAULT_PERMISSIONS if code not in by_code]
    if missing:
        for code in missing:
            perm = Permission(code=code, description=DEFAULT_PERMISSIONS[code])
            db.add(perm)
            by_code[code] = perm
        db.flush()
    return by_code


def _seed_organization_roles(db: Session, organization: Organization) -> dict[str, Role]:
    permissions_by_code = ensure_default_permissions(db)
    roles_by_name: dict[str, Role] = {}

    for role_name, (description, perm_codes) in DEFAULT_ROLE_PERMISSIONS.items():
        role = Role(
            organization_id=organization.id,
            name=role_name,
            description=description,
            is_system=True,
            permissions=[permissions_by_code[code] for code in perm_codes],
        )
        db.add(role)
        roles_by_name[role_name] = role

    db.flush()
    return roles_by_name


def _load_user_with_relations(db: Session, user_id: uuid.UUID, organization_id: uuid.UUID) -> User:
    set_tenant_context(db, organization_id)
    stmt = (
        select(User)
        .options(
            selectinload(User.organization),
            selectinload(User.roles).selectinload(Role.permissions),
        )
        .where(User.id == user_id, User.organization_id == organization_id)
    )
    return db.execute(stmt).scalar_one()


def register_organization(
    db: Session,
    payload: OrganizationRegisterRequest,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[Organization, User]:
    """Create a new tenant organization, seed default roles, and create its admin user."""
    slug = payload.organization_slug or _slugify(payload.organization_name)

    if _org_slug_exists(db, slug):
        raise ConflictError("An organization with this slug already exists.")

    if _user_email_exists(db, payload.admin_email):
        raise ConflictError("A user with this email already exists.")

    # Generate org ID up front and bind transaction-local RLS context before inserting.
    org_id = uuid.uuid4()
    set_tenant_context(db, org_id)

    org = Organization(id=org_id, name=payload.organization_name, slug=slug)
    db.add(org)
    db.flush()

    roles_by_name = _seed_organization_roles(db, org)
    admin_user = User(
        organization_id=org.id,
        email=payload.admin_email,
        full_name=payload.admin_full_name,
        hashed_password=hash_password(payload.admin_password),
    )
    db.add(admin_user)
    db.flush()

    db.add(
        UserRole(
            user_id=admin_user.id,
            role_id=roles_by_name["Organization Admin"].id,
            organization_id=org.id,
        )
    )

    record_audit_event(
        db,
        action="auth.register_organization",
        status="success",
        organization_id=org.id,
        user_id=admin_user.id,
        resource_type="organization",
        resource_id=str(org.id),
        ip_address=ip_address,
        user_agent=user_agent,
        details={"organization_slug": org.slug},
    )

    admin_user_id = admin_user.id
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Organization slug or user email is already in use.") from exc

    loaded_user = _load_user_with_relations(db, admin_user_id, org_id)
    return loaded_user.organization, loaded_user


def register_user_in_organization(
    db: Session,
    payload: UserRegisterRequest,
    *,
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> User:
    """Create a standard Employee user strictly inside the authenticated actor's organization."""
    if _user_email_exists(db, payload.email):
        raise ConflictError("A user with this email already exists.")

    set_tenant_context(db, actor.organization_id)
    employee_role = db.execute(
        select(Role).where(
            Role.organization_id == actor.organization_id,
            Role.name == "Employee",
        )
    ).scalar_one_or_none()
    if employee_role is None:
        raise RuntimeError("Default Employee role is missing for this organization.")

    new_user = User(
        organization_id=actor.organization_id,
        email=payload.email,
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
    )
    db.add(new_user)
    db.flush()

    db.add(
        UserRole(
            user_id=new_user.id,
            role_id=employee_role.id,
            organization_id=actor.organization_id,
        )
    )

    record_audit_event(
        db,
        action="auth.register_user",
        status="success",
        organization_id=actor.organization_id,
        user_id=actor.id,
        resource_type="user",
        resource_id=str(new_user.id),
        ip_address=ip_address,
        user_agent=user_agent,
        details={"assigned_role": "Employee"},
    )

    new_user_id = new_user.id
    actor_org_id = actor.organization_id
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("A user with this email already exists.") from exc

    return _load_user_with_relations(db, new_user_id, actor_org_id)


def authenticate_user(
    db: Session,
    payload: LoginRequest,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> User:
    """Authenticate a user by email and password, recording success/failure audit events."""
    resolved = _resolve_user_org_by_email(db, payload.email)
    if resolved is None:
        verify_dummy_password(payload.password)
        record_unscoped_login_failure(
            db,
            ip_address=ip_address,
            user_agent=user_agent,
            details={"reason": "invalid_credentials"},
        )
        raise AuthenticationError("Invalid email or password.")

    user_id, org_id = resolved
    set_tenant_context(db, org_id)

    stmt = (
        select(User)
        .options(
            selectinload(User.organization),
            selectinload(User.roles).selectinload(Role.permissions),
        )
        .where(User.id == user_id, User.organization_id == org_id)
    )
    user = db.execute(stmt).scalar_one_or_none()

    if user is None:
        verify_dummy_password(payload.password)
        record_unscoped_login_failure(
            db,
            ip_address=ip_address,
            user_agent=user_agent,
            details={"reason": "invalid_credentials"},
        )
        raise AuthenticationError("Invalid email or password.")

    if not verify_password(payload.password, user.hashed_password):
        record_audit_event(
            db,
            action="auth.login_failure",
            status="failure",
            organization_id=user.organization_id,
            user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            ip_address=ip_address,
            user_agent=user_agent,
            details={"reason": "invalid_credentials"},
            commit=True,
        )
        raise AuthenticationError("Invalid email or password.")

    if not user.is_active or user.organization is None or not user.organization.is_active:
        record_audit_event(
            db,
            action="auth.login_failure",
            status="failure",
            organization_id=user.organization_id,
            user_id=user.id,
            resource_type="user",
            resource_id=str(user.id),
            ip_address=ip_address,
            user_agent=user_agent,
            details={"reason": "inactive_account_or_organization"},
            commit=True,
        )
        raise AuthenticationError("Invalid email or password.")

    # Capture fields before commit expires ORM attributes under RLS transaction-local context.
    authed_user_id = user.id
    authed_org_id = user.organization_id
    record_audit_event(
        db,
        action="auth.login_success",
        status="success",
        organization_id=authed_org_id,
        user_id=authed_user_id,
        resource_type="user",
        resource_id=str(authed_user_id),
        ip_address=ip_address,
        user_agent=user_agent,
        commit=True,
    )
    return _load_user_with_relations(db, authed_user_id, authed_org_id)
