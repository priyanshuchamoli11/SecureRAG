from collections.abc import Callable
import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.security import TokenValidationError, decode_access_token
from app.database import get_db
from app.models.role import Role
from app.models.user import User

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Authenticate Bearer JWT and load the active user, org, and roles from PostgreSQL."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()

    try:
        payload = decode_access_token(credentials.credentials)
    except TokenValidationError:
        raise _unauthorized()

    user_id = uuid.UUID(str(payload["sub"]))
    token_org_id = uuid.UUID(str(payload["org_id"]))

    stmt = (
        select(User)
        .options(
            selectinload(User.organization),
            selectinload(User.roles).selectinload(Role.permissions),
        )
        .where(User.id == user_id)
    )
    user = db.execute(stmt).scalar_one_or_none()

    if user is None or not user.is_active:
        raise _unauthorized()
    if user.organization is None or not user.organization.is_active:
        raise _unauthorized()
    # Reject tokens whose tenant claim no longer matches server-side user record.
    if user.organization_id != token_org_id:
        raise _unauthorized()

    return user


def require_permission(permission_code: str) -> Callable[[User], User]:
    """Build a dependency requiring the authenticated user to hold a permission code."""

    def _checker(current_user: User = Depends(get_current_user)) -> User:
        if permission_code not in current_user.permission_codes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action",
            )
        return current_user

    return _checker
