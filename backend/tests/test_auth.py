from datetime import datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import create_engine, delete, select

from app.core.config import get_settings
from app.core.security import (
    TokenValidationError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.database import SessionLocal, set_tenant_context
from app.main import app
from app.models.audit_log import AuditLog
from app.models.organization import Organization
from app.models.user import User

client = TestClient(app, raise_server_exceptions=False)


def _admin_engine():
    return create_engine(get_settings().effective_migration_database_url, pool_pre_ping=True)


@pytest.fixture
def cleanup_test_orgs():
    created_slugs: list[str] = []
    yield created_slugs
    if not created_slugs:
        return
    eng = _admin_engine()
    try:
        with eng.begin() as conn:
            org_ids = list(
                conn.execute(
                    select(Organization.id).where(Organization.slug.in_(created_slugs))
                )
                .scalars()
                .all()
            )
            if org_ids:
                conn.execute(delete(AuditLog).where(AuditLog.organization_id.in_(org_ids)))
                conn.execute(delete(Organization).where(Organization.id.in_(org_ids)))
    finally:
        eng.dispose()


def _unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _register_org(slug: str, admin_email: str, password: str = "StrongPass123!"):
    return client.post(
        "/api/v1/auth/register-organization",
        json={
            "organization_name": f"Org {slug}",
            "organization_slug": slug,
            "admin_full_name": "Admin User",
            "admin_email": admin_email,
            "admin_password": password,
        },
    )


def test_argon2_password_hashing_and_verification() -> None:
    hashed = hash_password("MySecurePassword123!")
    assert hashed.startswith("$argon2id$")
    assert "MySecurePassword123!" not in hashed
    assert verify_password("MySecurePassword123!", hashed) is True
    assert verify_password("WrongPassword", hashed) is False
    assert verify_password("anything", "not-a-valid-hash") is False


def test_jwt_validation_rejects_expired_wrong_secret_and_alg_none() -> None:
    user_id = uuid.uuid4()
    org_id = uuid.uuid4()

    valid_token, expires_in = create_access_token(user_id=user_id, organization_id=org_id)
    assert expires_in > 0
    payload = decode_access_token(valid_token)
    assert payload["sub"] == str(user_id)
    assert payload["org_id"] == str(org_id)

    expired_token, _ = create_access_token(
        user_id=user_id,
        organization_id=org_id,
        expires_delta=timedelta(seconds=-5),
    )
    with pytest.raises(TokenValidationError):
        decode_access_token(expired_token)

    wrong_secret_token = jwt.encode(
        payload,
        "different-secret-key-that-is-at-least-32-chars",
        algorithm=get_settings().jwt_algorithm,
    )
    with pytest.raises(TokenValidationError):
        decode_access_token(wrong_secret_token)

    unsigned_token = jwt.encode(payload, None, algorithm="none")
    with pytest.raises(TokenValidationError):
        decode_access_token(unsigned_token)


def test_register_organization_creates_roles_hashed_password_and_audit(cleanup_test_orgs: list[str]) -> None:
    slug = _unique("acme")
    email = f"admin-{slug}@example.com"
    password = "AdminPassword123!"
    cleanup_test_orgs.append(slug)

    resp = _register_org(slug, email, password)
    assert resp.status_code == 201
    data = resp.json()
    assert data["token_type"] == "bearer"
    assert data["access_token"]
    assert data["organization"]["slug"] == slug
    assert data["user"]["email"] == email
    assert data["user"]["roles"] == ["Organization Admin"]
    assert "users:manage" in data["user"]["permissions"]
    assert "hashed_password" not in data["user"]
    assert "password" not in data["user"]

    # Duplicate slug and duplicate email must return 409.
    dup_slug = _register_org(slug, f"other-{slug}@example.com", password)
    assert dup_slug.status_code == 409
    dup_email = _register_org(_unique("other"), email, password)
    assert dup_email.status_code == 409

    # Verify DB stores Argon2 hash, all 4 default roles exist, and audit log omits secrets.
    org_id = uuid.UUID(data["organization"]["id"])
    with SessionLocal() as db:
        set_tenant_context(db, org_id)
        user = db.execute(select(User).where(User.email == email)).scalar_one()
        assert user.hashed_password.startswith("$argon2id$")
        assert user.hashed_password != password

        org = db.execute(select(Organization).where(Organization.slug == slug)).scalar_one()
        role_names = sorted(role.name for role in org.roles)
        assert role_names == ["Employee", "Finance", "HR", "Organization Admin"]

        audit = db.execute(
            select(AuditLog).where(
                AuditLog.organization_id == org.id,
                AuditLog.action == "auth.register_organization",
            )
        ).scalar_one()
        assert audit.status == "success"
        assert password not in str(audit.details)
        assert data["access_token"] not in str(audit.details)


def test_login_and_me_flow_with_audit_logging(cleanup_test_orgs: list[str]) -> None:
    slug = _unique("globex")
    email = f"boss-{slug}@example.com"
    password = "BossPassword123!"
    cleanup_test_orgs.append(slug)

    test_started_at = datetime.now(timezone.utc)
    reg_resp = _register_org(slug, email, password)
    assert reg_resp.status_code == 201
    org_id = uuid.UUID(reg_resp.json()["organization"]["id"])

    # Case-insensitive email login succeeds.
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": email.upper(), "password": password},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]

    me_resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_resp.status_code == 200
    assert me_resp.json()["user"]["email"] == email
    assert me_resp.json()["organization"]["slug"] == slug

    # Wrong password & unknown email return identical generic 401 message.
    bad_pw = client.post("/api/v1/auth/login", json={"email": email, "password": "wrong"})
    bad_email = client.post(
        "/api/v1/auth/login",
        json={"email": f"nobody-{slug}@example.com", "password": "wrong"},
    )
    assert bad_pw.status_code == 401
    assert bad_email.status_code == 401
    assert bad_pw.json() == bad_email.json()

    # Protected endpoint rejects missing / invalid tokens.
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer invalid"}).status_code == 401

    # Token with mismatched org_id claim must be rejected.
    user_id = uuid.UUID(login_resp.json()["user"]["id"])
    mismatched_token, _ = create_access_token(user_id=user_id, organization_id=uuid.uuid4())
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {mismatched_token}"}).status_code
        == 401
    )

    with SessionLocal() as db:
        set_tenant_context(db, org_id)
        org = db.execute(select(Organization).where(Organization.slug == slug)).scalar_one()
        actions = list(
            db.execute(select(AuditLog.action).where(AuditLog.organization_id == org.id)).scalars().all()
        )
        assert "auth.login_success" in actions
        assert "auth.login_failure" in actions

    # Clean up only the unknown-email failure audit row created during this test.
    eng = _admin_engine()
    try:
        with eng.begin() as conn:
            conn.execute(
                delete(AuditLog).where(
                    AuditLog.organization_id.is_(None),
                    AuditLog.action == "auth.login_failure",
                    AuditLog.created_at >= test_started_at,
                )
            )
    finally:
        eng.dispose()


def test_register_user_enforces_admin_and_ignores_client_org_or_role(
    cleanup_test_orgs: list[str],
) -> None:
    slug_a = _unique("tenant-a")
    slug_b = _unique("tenant-b")
    cleanup_test_orgs.extend([slug_a, slug_b])

    reg_a = _register_org(slug_a, f"admin-{slug_a}@example.com")
    reg_b = _register_org(slug_b, f"admin-{slug_b}@example.com")
    assert reg_a.status_code == 201 and reg_b.status_code == 201

    token_a = reg_a.json()["access_token"]
    org_a_id = reg_a.json()["organization"]["id"]
    org_b_id = reg_b.json()["organization"]["id"]

    # Unauthenticated user creation fails.
    emp_email = f"emp-{slug_a}@example.com"
    emp_password = "EmpPassword123!"
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"full_name": "Emp One", "email": emp_email, "password": emp_password},
        ).status_code
        == 401
    )

    # Admin A supplies Org B's ID and admin role — backend MUST ignore both!
    create_emp = client.post(
        "/api/v1/auth/register",
        headers={"Authorization": f"Bearer {token_a}"},
        json={
            "full_name": "Emp One",
            "email": emp_email,
            "password": emp_password,
            "organization_id": org_b_id,
            "role": "Organization Admin",
            "roles": ["Organization Admin"],
        },
    )
    assert create_emp.status_code == 201
    emp_data = create_emp.json()
    assert emp_data["organization_id"] == org_a_id
    assert emp_data["roles"] == ["Employee"]

    # Employee cannot create other users (403 Forbidden).
    emp_login = client.post("/api/v1/auth/login", json={"email": emp_email, "password": emp_password})
    assert emp_login.status_code == 200
    emp_token = emp_login.json()["access_token"]

    forbidden = client.post(
        "/api/v1/auth/register",
        headers={"Authorization": f"Bearer {emp_token}"},
        json={
            "full_name": "Emp Two",
            "email": f"emp2-{slug_a}@example.com",
            "password": emp_password,
        },
    )
    assert forbidden.status_code == 403
