import json
from typing import Any
import uuid

from sqlalchemy import func, select, text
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
    """Persist a tenant-scoped audit log record with sensitive keys stripped."""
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
    return event


def record_unscoped_login_failure(
    db: Session,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
    details: dict[str, Any] | None = None,
) -> uuid.UUID:
    """Record a failed login for an unknown email via the narrow SECURITY DEFINER helper.

    Used so audit_logs RLS remains strictly tenant-scoped without a global bypass policy.
    """
    event_id = uuid.uuid4()
    sanitized = _sanitize_details(details)
    result = db.execute(
        text(
            """
            SELECT public.app_record_unscoped_login_failure(
                CAST(:id AS uuid),
                :ip_address,
                :user_agent,
                CAST(:details AS jsonb)
            )
            """
        ),
        {
            "id": str(event_id),
            "ip_address": ip_address[:45] if ip_address else None,
            "user_agent": user_agent[:255] if user_agent else None,
            "details": json.dumps(sanitized) if sanitized is not None else None,
        },
    ).scalar_one()
    db.commit()
    return result


def list_audit_logs(
    db: Session,
    *,
    organization_id: uuid.UUID,
    action: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[AuditLog], int]:
    """Return paginated audit logs strictly scoped to the caller's organization."""
    filters = [AuditLog.organization_id == organization_id]
    if action:
        filters.append(AuditLog.action == action.strip())
    if status:
        filters.append(AuditLog.status == status.strip().lower())

    total = db.execute(select(func.count(AuditLog.id)).where(*filters)).scalar_one()
    items = list(
        db.execute(
            select(AuditLog)
            .where(*filters)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return items, int(total)
