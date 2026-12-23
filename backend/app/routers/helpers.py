from fastapi import Request

from app.models.role import Role
from app.models.user import User
from app.schemas.admin import RoleResponse
from app.schemas.auth import UserResponse


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def user_agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


def to_user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        organization_id=user.organization_id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        roles=sorted(role.name for role in user.roles),
        permissions=sorted(user.permission_codes),
        created_at=user.created_at,
    )


def to_role_response(role: Role) -> RoleResponse:
    return RoleResponse(
        id=role.id,
        organization_id=role.organization_id,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        permissions=sorted(perm.code for perm in role.permissions),
        created_at=role.created_at,
    )
