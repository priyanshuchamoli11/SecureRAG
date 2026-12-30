import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.core.config import get_settings
from app.database import clear_tenant_context, set_tenant_context
from app.main import app
from app.models.audit_log import AuditLog
from app.models.organization import Organization
from app.models.role import UserRole

client = TestClient(app, raise_server_exceptions=False)


def _admin_engine():
    return create_engine(get_settings().effective_migration_database_url, pool_pre_ping=True)


def _is_non_superuser_runtime_role() -> bool:
    eng = create_engine(get_settings().database_url, pool_pre_ping=True)
    try:
        with eng.connect() as conn:
            row = conn.execute(
                text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            ).fetchone()
            return bool(row and not row[0] and not row[1])
    finally:
        eng.dispose()


def _unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register_org(slug: str, email: str, password: str = "StrongPass123!"):
    resp = client.post(
        "/api/v1/auth/register-organization",
        json={
            "organization_name": f"Org {slug}",
            "organization_slug": slug,
            "admin_full_name": f"Admin {slug}",
            "admin_email": email,
            "admin_password": password,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_user(admin_token: str, email: str, name: str = "Team Member", password: str = "MemberPass123!"):
    resp = client.post(
        "/api/v1/auth/register",
        headers=_auth_headers(admin_token),
        json={"full_name": name, "email": email, "password": password},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _login(email: str, password: str = "MemberPass123!") -> str:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.fixture
def cleanup_orgs():
    slugs: list[str] = []
    yield slugs
    if not slugs:
        return
    eng = _admin_engine()
    try:
        with eng.begin() as conn:
            org_ids = list(
                conn.execute(select(Organization.id).where(Organization.slug.in_(slugs))).scalars().all()
            )
            if org_ids:
                conn.execute(delete(AuditLog).where(AuditLog.organization_id.in_(org_ids)))
                conn.execute(delete(Organization).where(Organization.id.in_(org_ids)))
    finally:
        eng.dispose()


def test_admin_lock_uses_select_for_update() -> None:
    from sqlalchemy.dialects import postgresql
    from app.services import admin_service

    captured: list[str] = []

    class FakeResult:
        def scalar_one_or_none(self):
            return uuid.uuid4()

    class FakeDB:
        def execute(self, stmt):
            captured.append(str(stmt.compile(dialect=postgresql.dialect())))
            return FakeResult()

    admin_service._lock_organization_for_admin_change(FakeDB(), uuid.uuid4())
    assert len(captured) == 1
    assert "FOR UPDATE" in captured[0]
    assert "organizations" in captured[0]


def test_update_document_blocks_scope_escalation_without_manage_permissions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace
    from app.schemas.document import DocumentUpdateRequest
    from app.services import document_service
    from app.services.errors import ForbiddenError

    org_id = uuid.uuid4()
    doc = SimpleNamespace(
        id=uuid.uuid4(),
        organization_id=org_id,
        title="Payroll",
        access_scope="restricted",
    )
    owner = SimpleNamespace(id=uuid.uuid4(), organization_id=org_id, permission_codes={"documents:read", "documents:upload"})
    admin = SimpleNamespace(
        id=uuid.uuid4(),
        organization_id=org_id,
        permission_codes={"documents:read", "documents:upload", "documents:manage_permissions"},
    )

    class FakeResult:
        def __init__(self, obj):
            self._obj = obj

        def scalar_one_or_none(self):
            return self._obj

        def scalar_one(self):
            return self._obj

    class FakeDB:
        def execute(self, stmt):
            return FakeResult(doc)

        def commit(self):
            pass

    monkeypatch.setattr(document_service, "set_tenant_context", lambda db, oid: None)
    monkeypatch.setattr(document_service, "_user_can_manage_document", lambda db, actor, d: True)
    monkeypatch.setattr(document_service, "record_audit_event", lambda *args, **kwargs: None)

    # Non-admin owner with can_manage=True CANNOT widen access_scope from restricted -> org.
    with pytest.raises(ForbiddenError):
        document_service.update_document(
            FakeDB(),
            doc.id,
            DocumentUpdateRequest(access_scope="org"),
            actor=owner,
        )
    assert doc.access_scope == "restricted"

    # Non-admin owner CAN still rename title (and send unchanged access_scope).
    updated = document_service.update_document(
        FakeDB(),
        doc.id,
        DocumentUpdateRequest(title="Payroll Final", access_scope="restricted"),
        actor=owner,
    )
    assert updated.title == "Payroll Final"

    # Admin with documents:manage_permissions CAN change access_scope.
    updated_admin = document_service.update_document(
        FakeDB(),
        doc.id,
        DocumentUpdateRequest(access_scope="org"),
        actor=admin,
    )
    assert updated_admin.access_scope == "org"


def test_cross_tenant_api_isolation(cleanup_orgs: list[str]) -> None:
    slug_a = _unique("iso-a")
    slug_b = _unique("iso-b")
    cleanup_orgs.extend([slug_a, slug_b])

    org_a = _register_org(slug_a, f"admin-{slug_a}@example.com")
    org_b = _register_org(slug_b, f"admin-{slug_b}@example.com")
    tok_a = org_a["access_token"]
    tok_b = org_b["access_token"]
    user_b_id = org_b["user"]["id"]

    # Org A admin creates a restricted doc; Org B admin creates a doc.
    doc_a = client.post(
        "/api/v1/documents",
        headers=_auth_headers(tok_a),
        json={"title": "A Secret", "filename": "a.pdf", "access_scope": "restricted"},
    )
    doc_b = client.post(
        "/api/v1/documents",
        headers=_auth_headers(tok_b),
        json={"title": "B Secret", "filename": "b.pdf", "access_scope": "org"},
    )
    assert doc_a.status_code == 201 and doc_b.status_code == 201
    doc_b_id = doc_b.json()["id"]

    # Org A admin CANNOT see, read, update, delete, or manage Org B user/roles/documents.
    users_a = client.get("/api/v1/users", headers=_auth_headers(tok_a)).json()
    assert all(u["organization_id"] == org_a["organization"]["id"] for u in users_a)
    assert client.get(f"/api/v1/users/{user_b_id}", headers=_auth_headers(tok_a)).status_code == 404
    assert (
        client.patch(
            f"/api/v1/users/{user_b_id}",
            headers=_auth_headers(tok_a),
            json={"full_name": "Hacked"},
        ).status_code
        == 404
    )

    roles_b = client.get("/api/v1/roles", headers=_auth_headers(tok_b)).json()
    role_b_id = roles_b[0]["id"]
    assert (
        client.patch(
            f"/api/v1/roles/{role_b_id}",
            headers=_auth_headers(tok_a),
            json={"description": "Tampered"},
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"/api/v1/users/{org_a['user']['id']}/roles",
            headers=_auth_headers(tok_a),
            json={"role_ids": [role_b_id]},
        ).status_code
        == 400
    )

    docs_a = client.get("/api/v1/documents", headers=_auth_headers(tok_a)).json()
    assert [d["id"] for d in docs_a] == [doc_a.json()["id"]]
    assert client.get(f"/api/v1/documents/{doc_b_id}", headers=_auth_headers(tok_a)).status_code == 404
    assert (
        client.put(
            f"/api/v1/documents/{doc_a.json()['id']}/permissions",
            headers=_auth_headers(tok_a),
            json={"grants": [{"role_id": role_b_id, "can_read": True}]},
        ).status_code
        == 400
    )
    assert (
        client.put(
            f"/api/v1/documents/{doc_a.json()['id']}/permissions",
            headers=_auth_headers(tok_a),
            json={"grants": [{"user_id": user_b_id, "can_read": True}]},
        ).status_code
        == 400
    )

    # Audit logs are strictly tenant-scoped.
    logs_a = client.get("/api/v1/audit-logs", headers=_auth_headers(tok_a)).json()
    assert logs_a["total"] >= 1
    assert all(item["organization_id"] == org_a["organization"]["id"] for item in logs_a["items"])


def test_rbac_custom_roles_guards_and_user_management(cleanup_orgs: list[str]) -> None:
    slug = _unique("rbac")
    cleanup_orgs.append(slug)

    org = _register_org(slug, f"admin-{slug}@example.com")
    admin_tok = org["access_token"]
    admin_id = org["user"]["id"]

    # Update organization name.
    updated_org = client.patch(
        "/api/v1/organization",
        headers=_auth_headers(admin_tok),
        json={"name": "Updated Corp"},
    )
    assert updated_org.status_code == 200
    assert updated_org.json()["name"] == "Updated Corp"

    # Self-deactivation and removing last Organization Admin role must be blocked.
    assert (
        client.patch(
            f"/api/v1/users/{admin_id}",
            headers=_auth_headers(admin_tok),
            json={"is_active": False},
        ).status_code
        == 400
    )
    roles = client.get("/api/v1/roles", headers=_auth_headers(admin_tok)).json()
    roles_by_name = {r["name"]: r for r in roles}
    assert (
        client.put(
            f"/api/v1/users/{admin_id}/roles",
            headers=_auth_headers(admin_tok),
            json={"role_ids": [roles_by_name["Employee"]["id"]]},
        ).status_code
        == 400
    )
    assert (
        client.delete(
            f"/api/v1/roles/{roles_by_name['Organization Admin']['id']}",
            headers=_auth_headers(admin_tok),
        ).status_code
        == 400
    )
    assert (
        client.put(
            f"/api/v1/roles/{roles_by_name['Organization Admin']['id']}/permissions",
            headers=_auth_headers(admin_tok),
            json={"permission_codes": ["documents:read"]},
        ).status_code
        == 400
    )

    # Create custom role, update permissions, then delete it.
    custom = client.post(
        "/api/v1/roles",
        headers=_auth_headers(admin_tok),
        json={"name": "Auditor", "description": "Read-only audit", "permission_codes": ["audit:read"]},
    )
    assert custom.status_code == 201
    custom_id = custom.json()["id"]

    # Duplicate role name returns 409.
    assert (
        client.post(
            "/api/v1/roles",
            headers=_auth_headers(admin_tok),
            json={"name": "Auditor", "permission_codes": []},
        ).status_code
        == 409
    )

    # Assign Auditor role to a new user; verify Employee cannot access admin endpoints.
    emp_email = f"auditor-{slug}@example.com"
    emp = _create_user(admin_tok, emp_email, name="Audit User")
    emp_tok = _login(emp_email)

    assert client.get("/api/v1/users", headers=_auth_headers(emp_tok)).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=_auth_headers(emp_tok)).status_code == 403
    assert client.post("/api/v1/roles", headers=_auth_headers(emp_tok), json={"name": "X"}).status_code == 403

    assigned = client.put(
        f"/api/v1/users/{emp['id']}/roles",
        headers=_auth_headers(admin_tok),
        json={"role_ids": [custom_id]},
    )
    assert assigned.status_code == 200
    assert assigned.json()["roles"] == ["Auditor"]

    # Immediately effective (no re-login needed because DB is queried every request!).
    assert client.get("/api/v1/audit-logs", headers=_auth_headers(emp_tok)).status_code == 200
    assert client.get("/api/v1/users", headers=_auth_headers(emp_tok)).status_code == 403

    # Delete custom role cleanly.
    assert client.delete(f"/api/v1/roles/{custom_id}", headers=_auth_headers(admin_tok)).status_code == 204


def test_document_level_permissions_enforced_in_queries(cleanup_orgs: list[str]) -> None:
    slug = _unique("docs")
    cleanup_orgs.append(slug)

    org = _register_org(slug, f"admin-{slug}@example.com")
    admin_tok = org["access_token"]
    roles = {r["name"]: r["id"] for r in client.get("/api/v1/roles", headers=_auth_headers(admin_tok)).json()}

    hr_email = f"hr-{slug}@example.com"
    emp1_email = f"emp1-{slug}@example.com"
    emp2_email = f"emp2-{slug}@example.com"
    hr_user = _create_user(admin_tok, hr_email, name="HR Manager")
    emp1 = _create_user(admin_tok, emp1_email, name="Alice")
    _create_user(admin_tok, emp2_email, name="Bob")

    client.put(
        f"/api/v1/users/{hr_user['id']}/roles",
        headers=_auth_headers(admin_tok),
        json={"role_ids": [roles["HR"]]},
    )
    hr_tok = _login(hr_email)
    emp1_tok = _login(emp1_email)
    emp2_tok = _login(emp2_email)

    # Org-wide doc & restricted HR doc.
    org_doc = client.post(
        "/api/v1/documents",
        headers=_auth_headers(admin_tok),
        json={"title": "Handbook", "filename": "handbook.pdf", "access_scope": "org"},
    ).json()
    hr_doc = client.post(
        "/api/v1/documents",
        headers=_auth_headers(admin_tok),
        json={"title": "Payroll", "filename": "payroll.pdf", "access_scope": "restricted"},
    ).json()

    # Grant HR role + explicit user exception for Alice (emp1) on Payroll.
    perms_resp = client.put(
        f"/api/v1/documents/{hr_doc['id']}/permissions",
        headers=_auth_headers(admin_tok),
        json={
            "grants": [
                {"role_id": roles["HR"], "can_read": True, "can_manage": False},
                {"user_id": emp1["id"], "can_read": True, "can_manage": False},
            ]
        },
    )
    assert perms_resp.status_code == 200

    # HR and Alice see both docs; Bob sees ONLY Handbook and gets 404 on Payroll.
    assert {d["id"] for d in client.get("/api/v1/documents", headers=_auth_headers(hr_tok)).json()} == {
        org_doc["id"],
        hr_doc["id"],
    }
    assert {d["id"] for d in client.get("/api/v1/documents", headers=_auth_headers(emp1_tok)).json()} == {
        org_doc["id"],
        hr_doc["id"],
    }
    assert {d["id"] for d in client.get("/api/v1/documents", headers=_auth_headers(emp2_tok)).json()} == {
        org_doc["id"],
    }
    assert client.get(f"/api/v1/documents/{hr_doc['id']}", headers=_auth_headers(emp2_tok)).status_code == 404
    assert client.get(f"/api/v1/documents/{hr_doc['id']}", headers=_auth_headers(emp1_tok)).status_code == 200
    assert (
        client.get(f"/api/v1/documents/{hr_doc['id']}/permissions", headers=_auth_headers(emp1_tok)).status_code
        == 403
    )


def test_db_composite_fk_blocks_cross_tenant_user_role(cleanup_orgs: list[str]) -> None:
    slug_a = _unique("fk-a")
    slug_b = _unique("fk-b")
    cleanup_orgs.extend([slug_a, slug_b])

    org_a = _register_org(slug_a, f"admin-{slug_a}@example.com")
    org_b = _register_org(slug_b, f"admin-{slug_b}@example.com")

    role_b_id = client.get("/api/v1/roles", headers=_auth_headers(org_b["access_token"])).json()[0]["id"]

    eng = _admin_engine()
    try:
        with eng.begin() as conn:
            with pytest.raises(IntegrityError):
                conn.execute(
                    UserRole.__table__.insert().values(
                        user_id=uuid.UUID(org_a["user"]["id"]),
                        role_id=uuid.UUID(role_b_id),
                        organization_id=uuid.UUID(org_a["organization"]["id"]),
                    )
                )
    finally:
        eng.dispose()


def test_postgres_rls_enforced_for_non_superuser_role(cleanup_orgs: list[str]) -> None:
    if not _is_non_superuser_runtime_role():
        pytest.skip("DATABASE_URL is not using a non-superuser role without BYPASSRLS.")

    slug_a = _unique("rls-a")
    slug_b = _unique("rls-b")
    cleanup_orgs.extend([slug_a, slug_b])

    org_a = _register_org(slug_a, f"admin-{slug_a}@example.com")
    org_b = _register_org(slug_b, f"admin-{slug_b}@example.com")
    org_a_id = uuid.UUID(org_a["organization"]["id"])
    org_b_id = uuid.UUID(org_b["organization"]["id"])

    from app.database import SessionLocal

    with SessionLocal() as db:
        # Unset tenant context -> fail-closed (0 rows visible on every tenant table).
        clear_tenant_context(db)
        for table in ("organizations", "users", "roles", "user_roles", "audit_logs", "documents"):
            assert db.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0

        # Bound to Org A -> strictly sees only Org A rows.
        set_tenant_context(db, org_a_id)
        org_ids = list(db.execute(text("SELECT id FROM organizations")).scalars().all())
        assert org_ids == [org_a_id]

        user_orgs = set(db.execute(text("SELECT organization_id FROM users")).scalars().all())
        assert user_orgs == {org_a_id}

        # Attempting to INSERT a row for Org B while bound to Org A MUST fail RLS check.
        with pytest.raises(ProgrammingError):
            db.execute(
                text(
                    "INSERT INTO roles (id, organization_id, name, is_system) "
                    "VALUES (:id, :org_id, 'ForbiddenRole', false)"
                ),
                {"id": str(uuid.uuid4()), "org_id": str(org_b_id)},
            )
        db.rollback()
