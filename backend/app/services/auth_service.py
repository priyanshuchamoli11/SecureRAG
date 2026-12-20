import re
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.security import hash_password, verify_dummy_password, verify_password
from app.models.organization import Organization
from app.models.role import Permission, Role
from app.models.user import User
from app.schemas.auth import (
    LoginRequest,
    OrganizationRegisterRequest,
    UserRegisterRequest,
)
from app.services.audit_service import record_audit_event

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
    "Organization Admin": ("Full administrative access within the organization", list(DEFAULT_PERMISSIONS.keys())),
    "HR": ("Human Resources department access", ["documents:upload", "documents:read", "chat:query"]),
    "Finance": ("Finance department access", ["documents:upload", "documents:read", "chat:query"]),
    "Employee": ("Standard employee access", ["documents:read", "chat:query"]),
}


class ConflictError(Exception):
    """Raised when a uniqueness constraint prevents creating a resource."""


class AuthenticationError(Exception):
    """Raised when login credentials are invalid or the account/org is inactive."""


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    if len(slug) >= 2:
        return slug[:100]
    if slug:
        return f"org-{slug}"
    return f"org-{uuid.uuid4().hex[:8]}"


def ensure_default_permissions(db: Session) -> dict[str, Permission]:
    """Ensure the global default permission catalog exists and return it by code."""
    existing = db.execute(select(Permission)).scalars().all()
    by_code = {perm.code: perm for perm in existing}

    created = False
    for code, description in DEFAULT_PERMISSIONS.items():
        if code not in by_code:
            perm = Permission(code=code, description=description)
            db.add(perm)
            by_code[code] = perm
            created = True

    if created:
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


def register_organization(
    db: Session,
    payload: OrganizationRegisterRequest,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[Organization, User]:
    """Create a new tenant organization, seed default roles, and create its admin user."""
    slug = payload.organization_slug or _slugify(payload.organization_name)

    if db.execute(select(Organization.id).where(Organization.slug == slug)).scalar_one_or_none():
        raise ConflictError("An organization with this slug already exists.")

    if db.execute(select(User.id).where(User.email == payload.admin_email)).scalar_one_or_none():
        raise ConflictError("A user with this email already exists.")

    org = Organization(name=payload.organization_name, slug=slug)
    db.add(org)
    db.flush()

    roles_by_name = _seed_organization_roles(db, org)
    admin_user = User(
        organization_id=org.id,
        email=payload.admin_email,
        full_name=payload.admin_full_name,
        hashed_password=hash_password(payload.admin_password),
        roles=[roles_by_name["Organization Admin"]],
    )
    db.add(admin_user)
    db.flush()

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

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Organization slug or user email is already in use.") from exc

    stmt = (
        select(User)
        .options(
            selectinload(User.organization),
            selectinload(User.roles).selectinload(Role.permissions),
        )
        .where(User.id == admin_user.id)
    )
    loaded_user = db.execute(stmt).scalar_one()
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
    if db.execute(select(User.id).where(User.email == payload.email)).scalar_one_or_none():
        raise ConflictError("A user with this email already exists.")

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
        roles=[employee_role],
    )
    db.add(new_user)
    db.flush()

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

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("A user with this email already exists.") from exc

    stmt = (
        select(User)
        .options(
            selectinload(User.organization),
            selectinload(User.roles).selectinload(Role.permissions),
        )
        .where(User.id == new_user.id)
    )
    return db.execute(stmt).scalar_one()


def authenticate_user(
    db: Session,
    payload: LoginRequest,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> User:
    """Authenticate a user by email and password, recording success/failure audit events."""
    stmt = (
        select(User)
        .options(
            selectinload(User.organization),
            selectinload(User.roles).selectinload(Role.permissions),
        )
        .where(User.email == payload.email)
    )
    user = db.execute(stmt).scalar_one_or_none()

    if user is None:
        verify_dummy_password(payload.password)
        record_audit_event(
            db,
            action="auth.login_failure",
            status="failure",
            resource_type="user",
            ip_address=ip_address,
            user_agent=user_agent,
            details={"reason": "invalid_credentials"},
            commit=True,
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

    record_audit_event(
        db,
        action="auth.login_success",
        status="success",
        organization_id=user.organization_id,
        user_id=user.id,
        resource_type="user",
        resource_id=str(user.id),
        ip_address=ip_address,
        user_agent=user_agent,
        commit=True,
    )
    return user
