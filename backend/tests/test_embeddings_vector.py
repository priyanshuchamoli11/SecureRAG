import math
import uuid

from fastapi.testclient import TestClient
import pymupdf
import pytest
from sqlalchemy import create_engine, delete, select

from app.core.config import get_settings
from app.main import app
from app.models.audit_log import AuditLog
from app.models.organization import Organization
from app.services.embedding_service import _validate_vectors, generate_embeddings, generate_query_embedding

client = TestClient(app, raise_server_exceptions=False)


def _admin_engine():
    return create_engine(get_settings().effective_migration_database_url, pool_pre_ping=True)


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


def _create_user(admin_token: str, email: str, password: str = "MemberPass123!"):
    resp = client.post(
        "/api/v1/auth/register",
        headers=_auth_headers(admin_token),
        json={"full_name": "Employee User", "email": email, "password": password},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _login(email: str, password: str = "MemberPass123!") -> str:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _build_pdf_bytes(text_content: str) -> bytes:
    doc = pymupdf.open()
    try:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 550, 780), text_content, fontsize=11)
        return doc.tobytes()
    finally:
        doc.close()


def _keyword_vector(text: str) -> list[float]:
    """Deterministic 384-d unit vector mapping topics to orthogonal axes for fast vector tests."""
    lower = text.lower()
    dim = get_settings().embedding_dimension
    vec = [0.0] * dim
    if "payroll" in lower or "bonus" in lower:
        vec[0] = 1.0
    if "holiday" in lower or "handbook" in lower:
        vec[1] = 1.0
    if "secret_b" in lower:
        vec[0] = 1.0
    if all(v == 0.0 for v in vec):
        vec[2] = 1.0
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec]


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


def test_embedding_service_validation() -> None:
    assert generate_embeddings([]) == []
    with pytest.raises(ValueError):
        generate_query_embedding("   ")
    with pytest.raises(ValueError):
        _validate_vectors([[0.1, 0.2]], expected_dim=384)


def test_pgvector_similarity_search_enforces_permissions_and_rls(
    cleanup_orgs: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.services.document_service.generate_embeddings",
        lambda texts: [_keyword_vector(t) for t in texts],
    )
    monkeypatch.setattr(
        "app.services.retrieval_service.generate_query_embedding",
        _keyword_vector,
    )

    slug_a = _unique("vec-a")
    slug_b = _unique("vec-b")
    cleanup_orgs.extend([slug_a, slug_b])

    org_a = _register_org(slug_a, f"admin-{slug_a}@example.com")
    org_b = _register_org(slug_b, f"admin-{slug_b}@example.com")
    tok_a = org_a["access_token"]
    tok_b = org_b["access_token"]

    alice_email = f"alice-{slug_a}@example.com"
    bob_email = f"bob-{slug_a}@example.com"
    alice = _create_user(tok_a, alice_email)
    _create_user(tok_a, bob_email)
    alice_tok = _login(alice_email)
    bob_tok = _login(bob_email)

    # Org A: restricted payroll doc (axis 0) + org-wide handbook (axis 1).
    payroll_resp = client.post(
        "/api/v1/documents/upload",
        headers=_auth_headers(tok_a),
        data={"title": "Executive Payroll", "access_scope": "restricted"},
        files={
            "file": (
                "payroll.pdf",
                _build_pdf_bytes("Executive payroll and annual bonus structure."),
                "application/pdf",
            )
        },
    )
    assert payroll_resp.status_code == 201, payroll_resp.text
    payroll_id = payroll_resp.json()["document"]["id"]
    assert payroll_resp.json()["embedded_count"] == payroll_resp.json()["chunk_count"]

    handbook_resp = client.post(
        "/api/v1/documents/upload",
        headers=_auth_headers(tok_a),
        data={"title": "Company Handbook", "access_scope": "org"},
        files={
            "file": (
                "handbook.pdf",
                _build_pdf_bytes("Company holiday schedule and handbook policies."),
                "application/pdf",
            )
        },
    )
    assert handbook_resp.status_code == 201, handbook_resp.text
    handbook_id = handbook_resp.json()["document"]["id"]

    # Org B: org-wide doc that also matches axis 0 (EXACT 1.0 cosine match!).
    org_b_resp = client.post(
        "/api/v1/documents/upload",
        headers=_auth_headers(tok_b),
        data={"title": "Globex Payroll", "access_scope": "org"},
        files={
            "file": (
                "globex.pdf",
                _build_pdf_bytes("SECRET_B confidential bonus details for Globex."),
                "application/pdf",
            )
        },
    )
    assert org_b_resp.status_code == 201, org_b_resp.text

    # Confirm chunk endpoint reports embedding metadata without leaking raw vector floats.
    chunks_resp = client.get(f"/api/v1/documents/{payroll_id}/chunks", headers=_auth_headers(tok_a))
    assert chunks_resp.status_code == 200
    assert chunks_resp.json()[0]["has_embedding"] is True
    assert chunks_resp.json()[0]["embedding_model"] == get_settings().embedding_model_name
    assert "embedding" not in chunks_resp.json()[0]

    # Bob searches for "payroll bonus" (exact match to restricted payroll & Org B!).
    # MUST NOT see Executive Payroll OR Globex Payroll!
    bob_search = client.post(
        "/api/v1/documents/search",
        headers=_auth_headers(bob_tok),
        json={"query": "payroll bonus", "top_k": 5},
    )
    assert bob_search.status_code == 200
    bob_doc_ids = {r["document_id"] for r in bob_search.json()["results"]}
    assert bob_doc_ids == {handbook_id}
    assert "bonus" not in bob_search.text.lower()
    assert "secret_b" not in bob_search.text.lower()

    # Grant Alice read access to Executive Payroll -> ranks #1 with similarity ~ 1.0!
    assert (
        client.put(
            f"/api/v1/documents/{payroll_id}/permissions",
            headers=_auth_headers(tok_a),
            json={"grants": [{"user_id": alice["id"], "can_read": True}]},
        ).status_code
        == 200
    )
    alice_search = client.post(
        "/api/v1/documents/search",
        headers=_auth_headers(alice_tok),
        json={"query": "payroll bonus", "top_k": 5},
    )
    assert alice_search.status_code == 200
    alice_results = alice_search.json()["results"]
    assert alice_results[0]["document_id"] == payroll_id
    assert alice_results[0]["page_number"] == 1
    assert alice_results[0]["similarity"] == pytest.approx(1.0, abs=1e-4)
    assert all("SECRET_B" not in r["content"] for r in alice_results)

    # Admin A searching with Org B doc_id filter returns 0 results (never leaks Org B).
    org_b_doc_id = org_b_resp.json()["document"]["id"]
    cross_search = client.post(
        "/api/v1/documents/search",
        headers=_auth_headers(tok_a),
        json={"query": "payroll bonus", "document_id": org_b_doc_id},
    )
    assert cross_search.status_code == 200
    assert cross_search.json()["result_count"] == 0

    # Audit log records document.search without logging chunk content.
    audit_resp = client.get(
        "/api/v1/audit-logs?action=document.search",
        headers=_auth_headers(tok_a),
    )
    assert audit_resp.status_code == 200
    assert audit_resp.json()["total"] >= 2
    assert "Executive payroll" not in audit_resp.text

    # Clean up uploaded PDF files on disk via DELETE.
    for tok, doc_id in ((tok_a, payroll_id), (tok_a, handbook_id), (tok_b, org_b_doc_id)):
        assert client.delete(f"/api/v1/documents/{doc_id}", headers=_auth_headers(tok)).status_code == 204
