from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_permission
from app.database import get_db
from app.models.user import User
from app.routers.helpers import client_ip, user_agent
from app.schemas.admin import OrganizationUpdateRequest
from app.schemas.auth import OrganizationResponse
from app.services.admin_service import update_organization
from app.services.errors import NotFoundError

router = APIRouter(prefix="/api/v1/organization", tags=["Organization"])


@router.get("", response_model=OrganizationResponse)
def get_organization_endpoint(
    current_user: User = Depends(get_current_user),
) -> OrganizationResponse:
    """Return the authenticated user's own organization."""
    return OrganizationResponse.model_validate(current_user.organization)


@router.patch("", response_model=OrganizationResponse)
def update_organization_endpoint(
    payload: OrganizationUpdateRequest,
    request: Request,
    current_user: User = Depends(require_permission("org:manage")),
    db: Session = Depends(get_db),
) -> OrganizationResponse:
    """Update the authenticated admin's organization settings."""
    try:
        org = update_organization(
            db,
            payload,
            actor=current_user,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return OrganizationResponse.model_validate(org)
