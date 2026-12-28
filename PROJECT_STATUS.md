# SecureRAG – Project Status

## Current Status
Phases 1, 2, 3, and 4 implemented; 24/24 backend tests (0 warnings) pass against live PostgreSQL 18.7 + `pgvector` as `securerag_app`. Live local Windows `sentence-transformers` inference is blocked by a Windows Application Control policy on `torch._C` / `regex._regex` DLLs (see Known Issues).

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

### Phase 4 – Embeddings and Vector Database
- [x] Install `pgvector==0.5.1` and `sentence-transformers==6.3.0` (`torch==2.16.0`, `httpx2==2.18.3`) and update `backend/requirements.txt`
- [x] Add embedding config (`EMBEDDING_MODEL_NAME`, `EMBEDDING_DIMENSION=384`, `EMBEDDING_BATCH_SIZE=32`) in `config.py` and `.env.example`
- [x] Add lazy thread-safe Sentence Transformers service (`backend/app/services/embedding_service.py`) with normalized vectors & dimension checks
- [x] Add `embedding` (`vector(384)`) and `embedding_model` columns + HNSW cosine index (`ix_document_chunks_embedding_hnsw`) via Alembic migration `d4a8f1c9e203`
- [x] Wire embeddings into `POST /api/v1/documents/upload` (computed before disk/DB writes) and add backfill helper (`backend/scripts/backfill_embeddings.py`)
- [x] Add single-query SQL + RLS permission-aware vector search (`backend/app/services/retrieval_service.py`, `POST /api/v1/documents/search`) with sanitized `document.search` audit logging
- [x] Add Phase 4 vector/permission/RLS test suite (`backend/tests/test_embeddings_vector.py`, total **24/24 tests passing, 0 warnings**)
- [ ] Run live `sentence-transformers/all-MiniLM-L6-v2` inference (blocked locally by Windows Application Control policy on `torch._C` & `regex._regex`; recommended to run backend in Docker/Linux)

## Pending Tasks (Aligned with AGENTS.md)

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
- **Windows Application Control blocking native ML DLLs:** On this Windows host, `import torch` (`torch._C`) and `import regex` (`regex._regex`) fail with `ImportError: DLL load failed ... An Application Control policy has blocked this file.` As a result, live local `all-MiniLM-L6-v2` inference could not be executed directly in the Windows `.venv` (though `pgvector`, HNSW indexing, and all 24/24 tests pass using deterministic 384-d unit vectors). Recommended fix: run the FastAPI backend inside a Linux Docker container (`Dockerfile` + `docker-compose.yml`), which also matches Render deployment.
- **Test client warning resolved:** Installing `httpx2` eliminated the prior `StarletteDeprecationWarning` (24/24 tests pass with 0 warnings).
- **Rate limiting & token revocation:** Login rate limiting and server-side JWT revocation/refresh tokens are not yet implemented.
- **Scanned PDFs (OCR):** Image-only PDFs with no extractable text are rejected cleanly with `400`; OCR is not yet supported.
- **Local file storage:** Uploaded PDFs are stored on local disk under `backend/uploads/<org_id>/<doc_id>.pdf`; evaluate object storage (S3/R2) for production deployments.
- **Migration role requirement:** Because tenant tables use `FORCE ROW LEVEL SECURITY`, the migration owner role (owner of the `SECURITY DEFINER` bootstrap helpers) must be a superuser or hold `BYPASSRLS`.
- **Frontend token storage:** Access tokens are stored in `localStorage` for local development; evaluate migrating to `HttpOnly`, `Secure`, `SameSite` cookies in Phase 7.
- **Browser E2E check not run:** Interactive browser testing against running frontend + backend servers has not yet been executed.
- **Local service note:** A separate native Windows `postgresql-x64-18` service runs on port `5432`; SecureRAG uses Docker container `securerag-db` mapped to port `5433`.

## Current Development Phase
Phase 4 – Embeddings and Vector Database (implemented & DB/API tests passing; live model execution pending Linux Docker container or host policy resolution).

## Next Task
1. Decide how to run live `all-MiniLM-L6-v2` embeddings locally (recommended: containerize the FastAPI backend in Docker/Linux so PyTorch runs cleanly without Windows Application Control blocking DLLs).
2. Start **Phase 5 – Permission-Aware RAG Pipeline** (`chat_sessions`/`chat_messages` models, Gemini API integration built on `search_authorized_chunks()`, cited answers, and chat audit logging).

## Important Notes
- Follow AGENTS.md instructions.
- Never expose API keys or credentials.
- Update this file after completing every major milestone.
- Test all security-sensitive features before marking them complete.
