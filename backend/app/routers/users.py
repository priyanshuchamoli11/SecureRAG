import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.dependencies import require_permission
from app.database import get_db
from app.models.user import User
from app.routers.helpers import client_ip, to_user_response, user_agent
from app.schemas.admin import UserRolesUpdateRequest, UserUpdateRequest
from app.schemas.auth import UserResponse
from app.services.admin_service import (
    get_user,
    list_users,
    replace_user_roles,
    update_user,
)
from app.services.errors import NotFoundError, ValidationDomainError

router = APIRouter(prefix="/api/v1/users", tags=["Users"])


@router.get("", response_model=list[UserResponse])
def list_users_endpoint(
    current_user: User = Depends(require_permission("users:manage")),
    db: Session = Depends(get_db),
) -> list[UserResponse]:
    """List all users belonging to the authenticated admin's organization."""
    users = list_users(db, organization_id=current_user.organization_id)
    return [to_user_response(u) for u in users]


@router.get("/{user_id}", response_model=UserResponse)
def get_user_endpoint(
    user_id: uuid.UUID,
    current_user: User = Depends(require_permission("users:manage")),
    db: Session = Depends(get_db),
) -> UserResponse:
    """Fetch a single user within the caller's organization (404 for cross-tenant IDs)."""
    try:
        user = get_user(db, organization_id=current_user.organization_id, user_id=user_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return to_user_response(user)


@router.patch("/{user_id}", response_model=UserResponse)
def update_user_endpoint(
    user_id: uuid.UUID,
    payload: UserUpdateRequest,
    request: Request,
    current_user: User = Depends(require_permission("users:manage")),
    db: Session = Depends(get_db),
) -> UserResponse:
    """Update a user's profile or active state within the caller's organization."""
    try:
        user = update_user(
            db,
            user_id,
            payload,
            actor=current_user,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValidationDomainError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return to_user_response(user)


@router.put("/{user_id}/roles", response_model=UserResponse)
def replace_user_roles_endpoint(
    user_id: uuid.UUID,
    payload: UserRolesUpdateRequest,
    request: Request,
    current_user: User = Depends(require_permission("roles:manage")),
    db: Session = Depends(get_db),
) -> UserResponse:
    """Replace the roles assigned to a user using roles from the same organization."""
    try:
        user = replace_user_roles(
            db,
            user_id,
            payload,
            actor=current_user,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValidationDomainError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return to_user_response(user)
