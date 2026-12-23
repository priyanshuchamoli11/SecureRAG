import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.core.dependencies import require_any_permission, require_permission
from app.database import get_db
from app.models.user import User
from app.routers.helpers import client_ip, to_role_response, user_agent
from app.schemas.admin import (
    PermissionResponse,
    RoleCreateRequest,
    RolePermissionsUpdateRequest,
    RoleResponse,
    RoleUpdateRequest,
)
from app.services.admin_service import (
    create_role,
    delete_role,
    list_permissions,
    list_roles,
    replace_role_permissions,
    update_role,
)
from app.services.errors import ConflictError, NotFoundError, ValidationDomainError

router = APIRouter(prefix="/api/v1", tags=["RBAC"])


@router.get("/permissions", response_model=list[PermissionResponse])
def list_permissions_endpoint(
    current_user: User = Depends(require_permission("roles:manage")),
    db: Session = Depends(get_db),
) -> list[PermissionResponse]:
    """List the global permission catalog."""
    _ = current_user
    perms = list_permissions(db)
    return [PermissionResponse.model_validate(p) for p in perms]


@router.get("/roles", response_model=list[RoleResponse])
def list_roles_endpoint(
    current_user: User = Depends(
        require_any_permission("roles:manage", "users:manage", "documents:manage_permissions")
    ),
    db: Session = Depends(get_db),
) -> list[RoleResponse]:
    """List all roles defined inside the caller's organization."""
    roles = list_roles(db, organization_id=current_user.organization_id)
    return [to_role_response(r) for r in roles]


@router.post("/roles", response_model=RoleResponse, status_code=status.HTTP_201_CREATED)
def create_role_endpoint(
    payload: RoleCreateRequest,
    request: Request,
    current_user: User = Depends(require_permission("roles:manage")),
    db: Session = Depends(get_db),
) -> RoleResponse:
    """Create a custom role scoped to the caller's organization."""
    try:
        role = create_role(
            db,
            payload,
            actor=current_user,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValidationDomainError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return to_role_response(role)


@router.patch("/roles/{role_id}", response_model=RoleResponse)
def update_role_endpoint(
    role_id: uuid.UUID,
    payload: RoleUpdateRequest,
    request: Request,
    current_user: User = Depends(require_permission("roles:manage")),
    db: Session = Depends(get_db),
) -> RoleResponse:
    """Update a role's name or description (system roles cannot be renamed)."""
    try:
        role = update_role(
            db,
            role_id,
            payload,
            actor=current_user,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValidationDomainError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return to_role_response(role)


@router.put("/roles/{role_id}/permissions", response_model=RoleResponse)
def replace_role_permissions_endpoint(
    role_id: uuid.UUID,
    payload: RolePermissionsUpdateRequest,
    request: Request,
    current_user: User = Depends(require_permission("roles:manage")),
    db: Session = Depends(get_db),
) -> RoleResponse:
    """Replace the permission set granted by a role in the caller's organization."""
    try:
        role = replace_role_permissions(
            db,
            role_id,
            payload,
            actor=current_user,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValidationDomainError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return to_role_response(role)


@router.delete("/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_role_endpoint(
    role_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_permission("roles:manage")),
    db: Session = Depends(get_db),
) -> Response:
    """Delete a custom role from the caller's organization."""
    try:
        delete_role(
            db,
            role_id,
            actor=current_user,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValidationDomainError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
