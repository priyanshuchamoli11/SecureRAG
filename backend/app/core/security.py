from datetime import datetime, timedelta, timezone
from typing import Any
import uuid

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
import jwt
from jwt.exceptions import InvalidTokenError

from app.core.config import get_settings

_password_hasher = PasswordHasher()

# Used during login for unknown emails to reduce timing differences vs. valid users.
_DUMMY_HASH = _password_hasher.hash("not-the-real-password-timing-guard")


class TokenValidationError(Exception):
    """Raised when a JWT fails signature, claim, or expiration validation."""


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against an Argon2 hash."""
    try:
        return _password_hasher.verify(hashed_password, password)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def verify_dummy_password(password: str) -> None:
    """Perform a dummy Argon2 verification to equalize timing for unknown emails."""
    verify_password(password, _DUMMY_HASH)


def create_access_token(
    *,
    user_id: uuid.UUID,
    organization_id: uuid.UUID,
    expires_delta: timedelta | None = None,
) -> tuple[str, int]:
    """Create a signed JWT access token.

    Returns a tuple of (encoded_token, expires_in_seconds).
    """
    settings = get_settings()
    now = datetime.now(timezone.utc)
    delta = expires_delta or timedelta(minutes=settings.jwt_access_token_expire_minutes)
    expire = now + delta

    payload: dict[str, Any] = {
        "sub": str(user_id),
        "org_id": str(organization_id),
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": expire,
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, int(delta.total_seconds())


def decode_access_token(token: str) -> dict[str, Any]:
    """Validate and decode a JWT access token strictly."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "org_id", "type", "exp", "iat"]},
        )
    except InvalidTokenError as exc:
        raise TokenValidationError("Invalid or expired token.") from exc

    if payload.get("type") != "access":
        raise TokenValidationError("Invalid token type.")

    try:
        uuid.UUID(str(payload["sub"]))
        uuid.UUID(str(payload["org_id"]))
    except (ValueError, TypeError) as exc:
        raise TokenValidationError("Invalid token subject claims.") from exc

    return payload
