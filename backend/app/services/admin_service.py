import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import set_tenant_context
from app.models.organization import Organization
from app.models.role import Permission, Role, UserRole
from app.models.user import User
from app.schemas.admin import (
    OrganizationUpdateRequest,
    RoleCreateRequest,
    RolePermissionsUpdateRequest,
    RoleUpdateRequest,
    UserRolesUpdateRequest,
    UserUpdateRequest,
)
from app.services.audit_service import record_audit_event
from app.services.errors import ConflictError, NotFoundError, ValidationDomainError

REQUIRED_ADMIN_PERMISSIONS = {"org:manage", "users:manage", "roles:manage"}


def _load_org_user(db: Session, organization_id: uuid.UUID, user_id: uuid.UUID) -> User | None:
    set_tenant_context(db, organization_id)
    stmt = (
        select(User)
        .options(
            selectinload(User.organization),
            selectinload(User.roles).selectinload(Role.permissions),
        )
        .where(User.id == user_id, User.organization_id == organization_id)
    )
    return db.execute(stmt).scalar_one_or_none()


def _load_org_role(db: Session, organization_id: uuid.UUID, role_id: uuid.UUID) -> Role | None:
    set_tenant_context(db, organization_id)
    stmt = (
        select(Role)
        .options(selectinload(Role.permissions))
        .where(Role.id == role_id, Role.organization_id == organization_id)
    )
    return db.execute(stmt).scalar_one_or_none()


def _resolve_permissions(db: Session, codes: list[str]) -> list[Permission]:
    unique_codes = sorted(set(codes))
    if not unique_codes:
        return []
    perms = list(
        db.execute(select(Permission).where(Permission.code.in_(unique_codes))).scalars().all()
    )
    found_codes = {p.code for p in perms}
    unknown = sorted(set(unique_codes) - found_codes)
    if unknown:
        raise ValidationDomainError(f"Unknown permission code(s): {', '.join(unknown)}.")
    return perms


def update_organization(
    db: Session,
    payload: OrganizationUpdateRequest,
    *,
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Organization:
    set_tenant_context(db, actor.organization_id)
    org = db.execute(
        select(Organization).where(Organization.id == actor.organization_id)
    ).scalar_one_or_none()
    if org is None:
        raise NotFoundError("Organization not found.")

    actor_org_id = actor.organization_id
    org.name = payload.name
    record_audit_event(
        db,
        action="organization.updated",
        status="success",
        organization_id=actor_org_id,
        user_id=actor.id,
        resource_type="organization",
        resource_id=str(actor_org_id),
        ip_address=ip_address,
        user_agent=user_agent,
        details={"updated_fields": ["name"]},
    )
    db.commit()

    set_tenant_context(db, actor_org_id)
    return db.execute(select(Organization).where(Organization.id == actor_org_id)).scalar_one()


def list_users(db: Session, *, organization_id: uuid.UUID) -> list[User]:
    set_tenant_context(db, organization_id)
    stmt = (
        select(User)
        .options(selectinload(User.roles).selectinload(Role.permissions))
        .where(User.organization_id == organization_id)
        .order_by(User.created_at.asc())
    )
    return list(db.execute(stmt).scalars().all())


def get_user(db: Session, *, organization_id: uuid.UUID, user_id: uuid.UUID) -> User:
    user = _load_org_user(db, organization_id, user_id)
    if user is None:
        raise NotFoundError("User not found.")
    return user


def _lock_organization_for_admin_change(db: Session, organization_id: uuid.UUID) -> None:
    """Serialize concurrent admin demotions/deactivations within the same organization."""
    db.execute(
        select(Organization.id)
        .where(Organization.id == organization_id)
        .with_for_update()
    ).scalar_one_or_none()


def _count_active_org_admins(db: Session, organization_id: uuid.UUID) -> int:
    stmt = (
        select(func.count(func.distinct(User.id)))
        .join(UserRole, (UserRole.user_id == User.id) & (UserRole.organization_id == User.organization_id))
        .join(Role, (Role.id == UserRole.role_id) & (Role.organization_id == UserRole.organization_id))
        .where(
            User.organization_id == organization_id,
            User.is_active.is_(True),
            Role.name == "Organization Admin",
        )
    )
    return int(db.execute(stmt).scalar_one())


def update_user(
    db: Session,
    user_id: uuid.UUID,
    payload: UserUpdateRequest,
    *,
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> User:
    user = _load_org_user(db, actor.organization_id, user_id)
    if user is None:
        raise NotFoundError("User not found.")

    updated_fields: list[str] = []
    if payload.full_name is not None:
        user.full_name = payload.full_name
        updated_fields.append("full_name")

    if payload.is_active is not None and payload.is_active != user.is_active:
        if user.id == actor.id and not payload.is_active:
            raise ValidationDomainError("You cannot deactivate your own account.")
        if not payload.is_active and any(r.name == "Organization Admin" for r in user.roles):
            _lock_organization_for_admin_change(db, actor.organization_id)
            if _count_active_org_admins(db, actor.organization_id) <= 1:
                raise ValidationDomainError("Cannot deactivate the last active Organization Admin.")
        user.is_active = payload.is_active
        updated_fields.append("is_active")

    actor_org_id = actor.organization_id
    if updated_fields:
        record_audit_event(
            db,
            action="user.updated",
            status="success",
            organization_id=actor_org_id,
            user_id=actor.id,
            resource_type="user",
            resource_id=str(user.id),
            ip_address=ip_address,
            user_agent=user_agent,
            details={"updated_fields": updated_fields, "is_active": user.is_active},
        )
        db.commit()

    refreshed = _load_org_user(db, actor_org_id, user_id)
    if refreshed is None:
        raise NotFoundError("User not found.")
    return refreshed


def replace_user_roles(
    db: Session,
    user_id: uuid.UUID,
    payload: UserRolesUpdateRequest,
    *,
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> User:
    user = _load_org_user(db, actor.organization_id, user_id)
    if user is None:
        raise NotFoundError("User not found.")

    requested_ids = list(dict.fromkeys(payload.role_ids))
    roles = list(
        db.execute(
            select(Role).where(
                Role.organization_id == actor.organization_id,
                Role.id.in_(requested_ids),
            )
        )
        .scalars()
        .all()
    )
    if len(roles) != len(requested_ids):
        raise ValidationDomainError("One or more role IDs do not belong to your organization.")

    had_admin = any(r.name == "Organization Admin" for r in user.roles)
    will_have_admin = any(r.name == "Organization Admin" for r in roles)
    if had_admin and not will_have_admin and user.is_active:
        _lock_organization_for_admin_change(db, actor.organization_id)
        if _count_active_org_admins(db, actor.organization_id) <= 1:
            raise ValidationDomainError(
                "Cannot remove Organization Admin role from the last active admin."
            )

    db.execute(
        delete(UserRole).where(
            UserRole.user_id == user.id,
            UserRole.organization_id == actor.organization_id,
        )
    )
    for role in roles:
        db.add(
            UserRole(
                user_id=user.id,
                role_id=role.id,
                organization_id=actor.organization_id,
            )
        )

    actor_org_id = actor.organization_id
    role_names = sorted(role.name for role in roles)
    record_audit_event(
        db,
        action="rbac.user_roles_updated",
        status="success",
        organization_id=actor_org_id,
        user_id=actor.id,
        resource_type="user",
        resource_id=str(user.id),
        ip_address=ip_address,
        user_agent=user_agent,
        details={"roles": role_names},
    )
    db.commit()

    refreshed = _load_org_user(db, actor_org_id, user_id)
    if refreshed is None:
        raise NotFoundError("User not found.")
    return refreshed


def list_permissions(db: Session) -> list[Permission]:
    return list(db.execute(select(Permission).order_by(Permission.code.asc())).scalars().all())


def list_roles(db: Session, *, organization_id: uuid.UUID) -> list[Role]:
    set_tenant_context(db, organization_id)
    stmt = (
        select(Role)
        .options(selectinload(Role.permissions))
        .where(Role.organization_id == organization_id)
        .order_by(Role.is_system.desc(), Role.name.asc())
    )
    return list(db.execute(stmt).scalars().all())


def create_role(
    db: Session,
    payload: RoleCreateRequest,
    *,
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Role:
    set_tenant_context(db, actor.organization_id)
    existing = db.execute(
        select(Role.id).where(
            Role.organization_id == actor.organization_id,
            Role.name == payload.name,
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError("A role with this name already exists in your organization.")

    permissions = _resolve_permissions(db, payload.permission_codes)
    role = Role(
        organization_id=actor.organization_id,
        name=payload.name,
        description=payload.description,
        is_system=False,
        permissions=permissions,
    )
    db.add(role)
    db.flush()

    record_audit_event(
        db,
        action="rbac.role_created",
        status="success",
        organization_id=actor.organization_id,
        user_id=actor.id,
        resource_type="role",
        resource_id=str(role.id),
        ip_address=ip_address,
        user_agent=user_agent,
        details={"role_name": role.name, "permissions": sorted(p.code for p in permissions)},
    )

    actor_org_id = actor.organization_id
    role_id = role.id
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("A role with this name already exists in your organization.") from exc

    loaded = _load_org_role(db, actor_org_id, role_id)
    if loaded is None:
        raise NotFoundError("Role not found.")
    return loaded


def update_role(
    db: Session,
    role_id: uuid.UUID,
    payload: RoleUpdateRequest,
    *,
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Role:
    role = _load_org_role(db, actor.organization_id, role_id)
    if role is None:
        raise NotFoundError("Role not found.")

    updated_fields: list[str] = []
    if payload.name is not None and payload.name != role.name:
        if role.is_system:
            raise ValidationDomainError("System roles cannot be renamed.")
        duplicate = db.execute(
            select(Role.id).where(
                Role.organization_id == actor.organization_id,
                Role.name == payload.name,
                Role.id != role.id,
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            raise ConflictError("A role with this name already exists in your organization.")
        role.name = payload.name
        updated_fields.append("name")

    if payload.description is not None:
        role.description = payload.description
        updated_fields.append("description")

    actor_org_id = actor.organization_id
    if updated_fields:
        record_audit_event(
            db,
            action="rbac.role_updated",
            status="success",
            organization_id=actor_org_id,
            user_id=actor.id,
            resource_type="role",
            resource_id=str(role.id),
            ip_address=ip_address,
            user_agent=user_agent,
            details={"role_name": role.name, "updated_fields": updated_fields},
        )
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError("A role with this name already exists in your organization.") from exc

    refreshed = _load_org_role(db, actor_org_id, role_id)
    if refreshed is None:
        raise NotFoundError("Role not found.")
    return refreshed


def replace_role_permissions(
    db: Session,
    role_id: uuid.UUID,
    payload: RolePermissionsUpdateRequest,
    *,
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Role:
    role = _load_org_role(db, actor.organization_id, role_id)
    if role is None:
        raise NotFoundError("Role not found.")

    permissions = _resolve_permissions(db, payload.permission_codes)
    codes = {p.code for p in permissions}
    if role.is_system and role.name == "Organization Admin":
        missing = sorted(REQUIRED_ADMIN_PERMISSIONS - codes)
        if missing:
            raise ValidationDomainError(
                "Organization Admin role must retain core permissions: " + ", ".join(missing) + "."
            )

    actor_org_id = actor.organization_id
    role.permissions = permissions
    record_audit_event(
        db,
        action="rbac.role_permissions_updated",
        status="success",
        organization_id=actor_org_id,
        user_id=actor.id,
        resource_type="role",
        resource_id=str(role.id),
        ip_address=ip_address,
        user_agent=user_agent,
        details={"role_name": role.name, "permissions": sorted(codes)},
    )
    db.commit()

    refreshed = _load_org_role(db, actor_org_id, role_id)
    if refreshed is None:
        raise NotFoundError("Role not found.")
    return refreshed


def delete_role(
    db: Session,
    role_id: uuid.UUID,
    *,
    actor: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    role = _load_org_role(db, actor.organization_id, role_id)
    if role is None:
        raise NotFoundError("Role not found.")
    if role.is_system:
        raise ValidationDomainError("System roles cannot be deleted.")

    role_name = role.name
    db.delete(role)
    record_audit_event(
        db,
        action="rbac.role_deleted",
        status="success",
        organization_id=actor.organization_id,
        user_id=actor.id,
        resource_type="role",
        resource_id=str(role_id),
        ip_address=ip_address,
        user_agent=user_agent,
        details={"role_name": role_name},
    )
    db.commit()
