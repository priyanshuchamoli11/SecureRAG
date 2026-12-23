from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_permission
from app.core.security import create_access_token
from app.database import get_db
from app.models.organization import Organization
from app.models.user import User
from app.routers.helpers import client_ip, to_user_response, user_agent
from app.schemas.auth import (
    AuthUserResponse,
    LoginRequest,
    OrganizationRegisterRequest,
    OrganizationResponse,
    TokenResponse,
    UserRegisterRequest,
    UserResponse,
)
from app.services.auth_service import (
    AuthenticationError,
    ConflictError,
    authenticate_user,
    register_organization,
    register_user_in_organization,
)

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])


def _to_token_response(organization: Organization, user: User) -> TokenResponse:
    access_token, expires_in = create_access_token(
        user_id=user.id,
        organization_id=organization.id,
    )
    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=to_user_response(user),
        organization=OrganizationResponse.model_validate(organization),
    )


@router.post(
    "/register-organization",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_org_endpoint(
    payload: OrganizationRegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Register a new organization and its initial Organization Admin user."""
    try:
        organization, admin_user = register_organization(
            db,
            payload,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return _to_token_response(organization, admin_user)


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_user_endpoint(
    payload: UserRegisterRequest,
    request: Request,
    current_user: User = Depends(require_permission("users:manage")),
    db: Session = Depends(get_db),
) -> UserResponse:
    """Create a user in the authenticated admin's organization with default Employee role."""
    try:
        new_user = register_user_in_organization(
            db,
            payload,
            actor=current_user,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return to_user_response(new_user)


@router.post("/login", response_model=TokenResponse)
def login_endpoint(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Authenticate with email and password and return a JWT access token."""
    try:
        user = authenticate_user(
            db,
            payload,
            ip_address=client_ip(request),
            user_agent=user_agent(request),
        )
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    return _to_token_response(user.organization, user)


@router.get("/me", response_model=AuthUserResponse)
def me_endpoint(current_user: User = Depends(get_current_user)) -> AuthUserResponse:
    """Return the authenticated user's profile, organization, roles, and permissions."""
    return AuthUserResponse(
        user=to_user_response(current_user),
        organization=OrganizationResponse.model_validate(current_user.organization),
    )
