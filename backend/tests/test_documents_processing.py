from pathlib import Path
import uuid

from fastapi.testclient import TestClient
import pymupdf
import pytest
from sqlalchemy import create_engine, delete, select, text

from app.core.config import get_settings
from app.database import SessionLocal, clear_tenant_context, set_tenant_context
from app.main import app
from app.models.audit_log import AuditLog
from app.models.organization import Organization
from app.services.pdf_processor import ExtractedPage, chunk_pages
from app.services.storage_service import sanitize_display_filename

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


def _build_pdf_bytes(page_texts: list[str]) -> bytes:
    doc = pymupdf.open()
    try:
        for text_content in page_texts:
            page = doc.new_page()
            if text_content:
                page.insert_textbox(pymupdf.Rect(50, 50, 550, 780), text_content, fontsize=10)
        return doc.tobytes()
    finally:
        doc.close()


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


def test_sanitize_display_filename_prevents_traversal() -> None:
    assert sanitize_display_filename("../../secret/payroll.pdf") == "payroll.pdf"
    assert sanitize_display_filename(r"C:\evil\..\..\handbook?.pdf") == "handbook_.pdf"
    assert sanitize_display_filename("   ") == "document.pdf"


def test_chunk_pages_preserves_page_numbers_and_overlap() -> None:
    long_p1 = " ".join([f"Sentence {i} discusses security policies and tenant isolation." for i in range(45)])
    pages = [
        ExtractedPage(page_number=1, text=long_p1),
        ExtractedPage(page_number=2, text="Page two covers finance reimbursement guidelines."),
    ]
    chunks = chunk_pages(pages, chunk_size=300, chunk_overlap=60)
    assert len(chunks) >= 3
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert chunks[0].page_number == 1
    assert chunks[-1].page_number == 2
    assert all(c.char_count == len(c.content) and c.char_count > 0 for c in chunks)

    with pytest.raises(ValueError):
        chunk_pages(pages, chunk_size=200, chunk_overlap=200)


def test_upload_validation_rejects_bad_files(cleanup_orgs: list[str]) -> None:
    slug = _unique("pdf-val")
    cleanup_orgs.append(slug)
    org = _register_org(slug, f"admin-{slug}@example.com")
    tok = org["access_token"]

    # Non-PDF extension
    r1 = client.post(
        "/api/v1/documents/upload",
        headers=_auth_headers(tok),
        files={"file": ("notes.txt", b"hello world", "text/plain")},
    )
    assert r1.status_code == 400

    # Spoofed extension with invalid magic bytes
    r2 = client.post(
        "/api/v1/documents/upload",
        headers=_auth_headers(tok),
        files={"file": ("fake.pdf", b"not actually a pdf", "application/pdf")},
    )
    assert r2.status_code == 400

    # Empty file
    r3 = client.post(
        "/api/v1/documents/upload",
        headers=_auth_headers(tok),
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert r3.status_code == 400

    # Blank / image-only PDF with no extractable text
    blank_pdf = _build_pdf_bytes([""])
    r4 = client.post(
        "/api/v1/documents/upload",
        headers=_auth_headers(tok),
        files={"file": ("blank.pdf", blank_pdf, "application/pdf")},
    )
    assert r4.status_code == 400

    # Oversized upload returns 413
    max_bytes = get_settings().max_upload_size_bytes
    too_big = b"%PDF-1.4\n" + (b"0" * max_bytes)
    r5 = client.post(
        "/api/v1/documents/upload",
        headers=_auth_headers(tok),
        files={"file": ("big.pdf", too_big, "application/pdf")},
    )
    assert r5.status_code == 413


def test_pdf_upload_extraction_chunking_rls_and_cleanup(
    cleanup_orgs: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dim = get_settings().embedding_dimension
    monkeypatch.setattr(
        "app.services.document_service.generate_embeddings",
        lambda texts: [[1.0] + [0.0] * (dim - 1) for _ in texts],
    )
    slug_a = _unique("pdf-a")
    slug_b = _unique("pdf-b")
    cleanup_orgs.extend([slug_a, slug_b])

    org_a = _register_org(slug_a, f"admin-{slug_a}@example.com")
    org_b = _register_org(slug_b, f"admin-{slug_b}@example.com")
    tok_a = org_a["access_token"]
    tok_b = org_b["access_token"]
    org_a_id = uuid.UUID(org_a["organization"]["id"])

    emp_email = f"emp-{slug_a}@example.com"
    emp = _create_user(tok_a, emp_email)
    emp_tok = _login(emp_email)

    # Standard Employee lacks documents:upload -> 403.
    pdf_bytes = _build_pdf_bytes(
        [
            "Confidential HR policy page one. " * 25,
            "Annual leave and onboarding checklist on page two.",
        ]
    )
    assert (
        client.post(
            "/api/v1/documents/upload",
            headers=_auth_headers(emp_tok),
            files={"file": ("hr.pdf", pdf_bytes, "application/pdf")},
        ).status_code
        == 403
    )

    # Upload restricted multi-page PDF with path-traversal filename.
    upload_resp = client.post(
        "/api/v1/documents/upload",
        headers=_auth_headers(tok_a),
        data={"title": "HR Policy 2026", "access_scope": "restricted"},
        files={"file": ("../../hr_policy.pdf", pdf_bytes, "application/pdf")},
    )
    assert upload_resp.status_code == 201, upload_resp.text
    payload = upload_resp.json()
    doc = payload["document"]
    doc_id = doc["id"]
    assert doc["title"] == "HR Policy 2026"
    assert doc["filename"] == "hr_policy.pdf"
    assert doc["page_count"] == 2
    assert doc["status"] == "ready"
    assert payload["chunk_count"] >= 2

    stored_path = Path(get_settings().resolved_upload_dir) / str(org_a_id) / f"{doc_id}.pdf"
    assert stored_path.exists()

    # Admin A can read extracted chunks with page numbers.
    chunks_a = client.get(f"/api/v1/documents/{doc_id}/chunks", headers=_auth_headers(tok_a))
    assert chunks_a.status_code == 200
    chunk_list = chunks_a.json()
    assert len(chunk_list) == payload["chunk_count"]
    assert {c["page_number"] for c in chunk_list} == {1, 2}

    # Unpermitted Employee & Org B admin get 404 on chunks (no existence/content leak!).
    assert client.get(f"/api/v1/documents/{doc_id}/chunks", headers=_auth_headers(emp_tok)).status_code == 404
    assert client.get(f"/api/v1/documents/{doc_id}/chunks", headers=_auth_headers(tok_b)).status_code == 404

    # Grant Employee read permission -> Employee can now read chunks.
    assert (
        client.put(
            f"/api/v1/documents/{doc_id}/permissions",
            headers=_auth_headers(tok_a),
            json={"grants": [{"user_id": emp["id"], "can_read": True}]},
        ).status_code
        == 200
    )
    assert client.get(f"/api/v1/documents/{doc_id}/chunks", headers=_auth_headers(emp_tok)).status_code == 200

    # Direct PostgreSQL RLS check on document_chunks (fail-closed when unset).
    with SessionLocal() as db:
        clear_tenant_context(db)
        assert db.execute(text("SELECT count(*) FROM document_chunks")).scalar_one() == 0
        set_tenant_context(db, org_a_id)
        orgs = set(db.execute(text("SELECT organization_id FROM document_chunks")).scalars().all())
        assert orgs == {org_a_id}

    # Audit log contains document.uploaded without document content.
    audit_resp = client.get(
        "/api/v1/audit-logs?action=document.uploaded",
        headers=_auth_headers(tok_a),
    )
    assert audit_resp.status_code == 200
    assert audit_resp.json()["total"] == 1
    assert "Confidential HR policy" not in audit_resp.text

    # Delete removes DB row, cascades chunks, and deletes PDF file from disk.
    del_resp = client.delete(f"/api/v1/documents/{doc_id}", headers=_auth_headers(tok_a))
    assert del_resp.status_code == 204
    assert not stored_path.exists()
