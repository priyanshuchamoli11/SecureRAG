from typing import Any
import uuid

from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog

_SENSITIVE_KEY_FRAGMENTS = ("password", "token", "secret", "authorization", "api_key")


def _sanitize_details(details: dict[str, Any] | None) -> dict[str, Any] | None:
    if details is None:
        return None
    sanitized: dict[str, Any] = {}
    for key, value in details.items():
        if any(fragment in key.lower() for fragment in _SENSITIVE_KEY_FRAGMENTS):
            continue
        sanitized[key] = value
    return sanitized


def record_audit_event(
    db: Session,
    *,
    action: str,
    status: str,
    organization_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    details: dict[str, Any] | None = None,
    commit: bool = False,
) -> AuditLog:
    """Persist an audit log record with sensitive keys stripped."""
    event = AuditLog(
        organization_id=organization_id,
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        status=status,
        ip_address=ip_address[:45] if ip_address else None,
        user_agent=user_agent[:255] if user_agent else None,
        details=_sanitize_details(details),
    )
    db.add(event)
    if commit:
        db.commit()
        db.refresh(event)
    return event
