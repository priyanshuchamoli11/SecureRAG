# SecureRAG – Project Status

## Current Status
Phases 1, 2, and 3 complete and verified (PDF upload, PyMuPDF text extraction, overlapping page-cited chunking, `document_chunks` with forced RLS, 22/22 tests passing). Ready for Phase 4.

## Project Information
- Project: SecureRAG
- Type: Permission-Aware Multi-Tenant RAG SaaS
- Frontend: Next.js 16.5.3 + React 19.3.1 + TypeScript + Tailwind CSS v4 + shadcn/ui foundation
- Backend: FastAPI + Python (Python 3.14.5 in `backend/.venv`)
- Database: PostgreSQL 18.7 + `pgvector` 1.0.0 via Docker container `securerag-db` (`pgvector/pgvector:pg18`, mapped `5433 -> 5432`)
- Runtime DB Role: `securerag_app` (`NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE`)
- AI: Gemini API + Sentence Transformers

## Completed Tasks
### Phase 1 – Project Foundation and Authentication
- [x] Local project folder, Git, GitHub repository, `README.md`, `AGENTS.md`
- [x] FastAPI backend foundation (`config.py`, `database.py`, `main.py`, `/health`, CORS, non-leaking global exception handler)
- [x] Alembic migration setup (`alembic.ini`, `migrations/env.py`) reading `MIGRATION_DATABASE_URL` / `DATABASE_URL`
- [x] Initial ORM models & migration (`9301790b22b6`: `organizations`, `users`, `roles`, `permissions`, `role_permissions`, `user_roles`, `audit_logs`)
- [x] Argon2id password hashing, strict JWT creation/validation, auth dependencies, and `/api/v1/auth/*` endpoints
- [x] Next.js 16 + TypeScript + Tailwind v4 + shadcn/ui starter frontend (`/`, `/login`, `/register`, `/dashboard`)
- [x] Fix `frontend/.gitignore` to track `frontend/.env.example`
- [x] Create dedicated non-superuser PostgreSQL application role (`securerag_app`) via `backend/scripts/setup_db_roles.py` and split `DATABASE_URL` vs. `MIGRATION_DATABASE_URL`

### Phase 2 – Multi-Tenancy and RBAC
- [x] Migration `b7e4c1d2f901`: composite unique keys on `users`/`roles`, `organization_id` + composite foreign keys on `user_roles`, `documents` & `document_permissions` tables with composite same-tenant foreign keys
- [x] Narrow `SECURITY DEFINER` bootstrap helper functions (`app_org_slug_exists`, `app_user_email_exists`, `app_resolve_user_org_by_email`, `app_record_unscoped_login_failure`) with pinned `search_path`
- [x] Enable and `FORCE ROW LEVEL SECURITY` with fail-closed `app.current_org_id` policies on all 8 tenant-scoped tables (`organizations`, `users`, `roles`, `user_roles`, `role_permissions`, `audit_logs`, `documents`, `document_permissions`)
- [x] Transaction-local `set_tenant_context()` / `clear_tenant_context()` wired into `get_current_user()` and all services
- [x] Organization API (`/api/v1/organization`: `GET`, `PATCH`)
- [x] Users management API (`/api/v1/users`: `GET`, `GET /{id}`, `PATCH /{id}`, `PUT /{id}/roles`) with self-deactivation and last-admin lockout guards
- [x] Roles & permissions API (`/api/v1/permissions`, `/api/v1/roles`: full CRUD + permission replacement, system role protection)
- [x] Document metadata & document permissions API (`/api/v1/documents`: SQL-enforced permission-aware listing/read, create/update/delete, `GET`/`PUT /{id}/permissions`)
- [x] Audit logs read API (`/api/v1/audit-logs`: paginated, filterable, tenant-scoped)
- [x] Cross-tenant API, RBAC, document permission, composite FK, and live PostgreSQL RLS test suite (`backend/tests/test_rbac_rls.py`, total **18/18 tests passing**)

### Phase 3 – Document Upload and Processing
- [x] Install `pymupdf==2.3` (prebuilt wheel working cleanly on Python 3.14.5) and update `backend/requirements.txt`
- [x] Add upload/chunking config (`UPLOAD_DIR`, `MAX_UPLOAD_SIZE_MB`, `CHUNK_SIZE_CHARS`, `CHUNK_OVERLAP_CHARS`) in `config.py` and `.env.example`
- [x] Add safe tenant-isolated file storage helper (`backend/app/services/storage_service.py`) with UUID disk keys and path-traversal protection
- [x] Add PyMuPDF extraction & overlapping page-preserving chunker (`backend/app/services/pdf_processor.py`) with extension/MIME/size/magic-byte validation
- [x] Add `DocumentChunk` model, `documents.page_count`, and Alembic migration `c9f2a4b8e112` with composite same-tenant FK and forced fail-closed RLS on `document_chunks`
- [x] Add `POST /api/v1/documents/upload` and `GET /api/v1/documents/{id}/chunks` (SQL-enforced authorization + RLS) plus disk cleanup on delete
- [x] Add Phase 3 test suite (`backend/tests/test_documents_processing.py`, total **22/22 tests passing**)

## Pending Tasks (Aligned with AGENTS.md)

### Phase 4 – Embeddings and Vector Database
- [ ] Embedding generation (Sentence Transformers)
- [ ] `pgvector` chunk embedding column and vector index (with tenant RLS)

### Phase 5 – Permission-Aware RAG Pipeline
- [ ] Semantic search with DB-enforced organization and document permission filtering
- [ ] Gemini API integration
- [ ] Answers with document and page citations
- [ ] Audit logging for chat requests

### Phase 6 – Frontend Dashboards and Chat Interface
- [ ] Admin dashboard (users, roles, document permissions)
- [ ] Document management UI (PDF upload & sharing)
- [ ] AI chat interface with citations
- [ ] Audit log viewer

### Phase 7 – Security Testing and Deployment
- [ ] Security testing, rate limiting, token revocation/refresh, cookie auth evaluation
- [ ] RAG evaluation
- [ ] Docker / Docker Compose configuration
- [ ] Cloud deployment (Vercel + Render)

## Known Issues / Limitations
- **Test client warning:** `starlette.testclient` emits a deprecation warning suggesting `httpx2` instead of `httpx` (tests still pass 22/22).
- **Rate limiting & token revocation:** Login rate limiting and server-side JWT revocation/refresh tokens are not yet implemented.
- **Scanned PDFs (OCR):** Image-only PDFs with no extractable text are rejected cleanly with `400`; OCR is not yet supported.
- **Local file storage:** Uploaded PDFs are stored on local disk under `backend/uploads/<org_id>/<doc_id>.pdf`; evaluate object storage (S3/R2) for production deployments.
- **Embeddings not yet generated:** `document_chunks` stores extracted text and page metadata only; Sentence Transformers embeddings and `pgvector` similarity search arrive in Phase 4.
- **Migration role requirement:** Because tenant tables use `FORCE ROW LEVEL SECURITY`, the migration owner role (owner of the `SECURITY DEFINER` bootstrap helpers) must be a superuser or hold `BYPASSRLS`.
- **Python 3.14.5 wheel compatibility:** `pymupdf==2.3` installed cleanly; verify wheels before adding `sentence-transformers`, `torch`, and `pgvector` in Phase 4.
- **Frontend token storage:** Access tokens are stored in `localStorage` for local development; evaluate migrating to `HttpOnly`, `Secure`, `SameSite` cookies in Phase 7.
- **Browser E2E check not run:** Interactive browser testing against running frontend + backend servers has not yet been executed.
- **Local service note:** A separate native Windows `postgresql-x64-18` service runs on port `5432`; SecureRAG uses Docker container `securerag-db` mapped to port `5433`.

## Current Development Phase
Phase 3 – Document Upload and Processing (**complete**).

## Next Task
Start **Phase 4 – Embeddings and Vector Database**:
- Verify `sentence-transformers` and `pgvector` Python package compatibility on Python 3.14.5.
- Add `embedding` vector column (`pgvector`) + index to `document_chunks` via Alembic migration.
- Generate and store embeddings on PDF upload (and backfill helper for existing chunks).
- Verify tenant-isolated vector similarity search under forced RLS.

## Important Notes
- Follow AGENTS.md instructions.
- Never expose API keys or credentials.
- Update this file after completing every major milestone.
- Test all security-sensitive features before marking them complete.
