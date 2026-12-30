# SecureRAG – Project Status

## Current Status
Phases 1–5 implemented & verified against live PostgreSQL 18.7 + `pgvector` as `securerag_app` (**31/31 tests passing, 0 warnings, 11/11 tenant tables forced RLS**). All 4 audit fixes resolved. Ready for Phase 6 (live Gemini API call still needs `GEMINI_API_KEY`; live local PyTorch embeddings blocked by Windows Application Control).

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

### Phase 5 – Permission-Aware RAG Pipeline
- [x] Add Gemini & RAG settings (`GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS`, `RAG_TOP_K`, `RAG_MAX_CONTEXT_CHARS`, `RAG_MIN_SIMILARITY`) in `config.py` and `.env.example` (version `0.5.0`)
- [x] Add `ChatSession` & `ChatMessage` ORM models (`backend/app/models/chat.py`) and Alembic migration `e7b2d9a1c405` with composite same-tenant FKs and forced fail-closed RLS
- [x] Add Gemini REST client & prompt-injection-guarded prompt builder (`backend/app/services/llm_service.py`) sending API key via `x-goog-api-key` header (zero extra SDK dependencies)
- [x] Add permission-aware RAG orchestrator (`backend/app/services/rag_service.py`) sending only SQL+RLS-authorized chunks to Gemini, skipping LLM on 0 matches, persisting citations & sanitized `chat.query` audit logs
- [x] Add chat endpoints (`backend/app/routers/chat.py`, `backend/app/schemas/chat.py`): `POST /api/v1/chat/query`, `GET /api/v1/chat/sessions`, `GET /api/v1/chat/sessions/{id}`, `DELETE /api/v1/chat/sessions/{id}` (user-private + tenant-isolated)
- [x] Add Phase 5 test suite (`backend/tests/test_rag_pipeline.py`) — all unit & live DB/RLS tests passing
- [x] Apply migration `e7b2d9a1c405` (round-trip verified) and run full pytest suite against live `securerag-db` (**31/31 passed, 0 warnings**)
- [x] Audit fixes applied & tested: XML/source-tag escaping (`llm_service.py`), release DB transaction before Gemini call (`rag_service.py`), `SELECT ... FOR UPDATE` org lock for last-admin guard (`admin_service.py`), and `access_scope` escalation guard returning `403` (`document_service.py`, `documents.py`, `errors.py`)
- [ ] Configure `GEMINI_API_KEY` in `backend/.env` and verify live end-to-end Gemini response

## Pending Tasks (Aligned with AGENTS.md)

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
- **Windows Application Control blocking native ML DLLs & venv `.exe` shims:** On this Windows host, `import torch` (`torch._C`), `import regex` (`regex._regex`), and `.venv\Scripts\{alembic,pytest}.exe` shims are blocked by Windows Application Control policy. Use `.\.venv\Scripts\python.exe -m {alembic,pytest,uvicorn}` natively, or run the FastAPI backend inside a Linux Docker container (`Dockerfile` + `docker-compose.yml`).
- **`GEMINI_API_KEY` not yet configured:** `/api/v1/chat/query` returns `503` cleanly when invoked with authorized chunks until `GEMINI_API_KEY` is added to `backend/.env`.
- **Test client warning resolved:** Installing `httpx2` eliminated the prior `StarletteDeprecationWarning` (24/24 tests pass with 0 warnings).
- **Rate limiting & token revocation:** Login rate limiting and server-side JWT revocation/refresh tokens are not yet implemented.
- **Scanned PDFs (OCR):** Image-only PDFs with no extractable text are rejected cleanly with `400`; OCR is not yet supported.
- **Local file storage:** Uploaded PDFs are stored on local disk under `backend/uploads/<org_id>/<doc_id>.pdf`; evaluate object storage (S3/R2) for production deployments.
- **Migration role requirement:** Because tenant tables use `FORCE ROW LEVEL SECURITY`, the migration owner role (owner of the `SECURITY DEFINER` bootstrap helpers) must be a superuser or hold `BYPASSRLS`.
- **Frontend token storage:** Access tokens are stored in `localStorage` for local development; evaluate migrating to `HttpOnly`, `Secure`, `SameSite` cookies in Phase 7.
- **Browser E2E check not run:** Interactive browser testing against running frontend + backend servers has not yet been executed.
- **Local service note:** A separate native Windows `postgresql-x64-18` service runs on port `5432`; SecureRAG uses Docker container `securerag-db` mapped to port `5433`.

## Current Development Phase
Phase 5 – Permission-Aware RAG Pipeline (**complete & verified — 31/31 tests passing**). Ready for Phase 6.

## Next Task
1. Commit Phase 5 + the 4 audit fixes when ready.
2. Add `GEMINI_API_KEY` to `backend/.env` to test live Gemini responses.
3. Proceed to **Phase 6 – Frontend Dashboards and Chat Interface** (Admin users/roles/permissions dashboard, PDF upload & sharing UI, AI chat with inline citations, and audit log viewer).

## Important Notes
- Follow AGENTS.md instructions.
- Never expose API keys or credentials.
- Update this file after completing every major milestone.
- Test all security-sensitive features before marking them complete.
