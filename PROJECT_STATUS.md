# SecureRAG – Project Status

## Current Status
Phase 1 complete (Milestones 1A, 1B, and 1C implemented and verified). Ready to begin Phase 2.

## Project Information
- Project: SecureRAG
- Type: Permission-Aware Multi-Tenant RAG SaaS
- Frontend: Next.js 16.5.3 + React 19.3.1 + TypeScript + Tailwind CSS v4 + shadcn/ui foundation
- Backend: FastAPI + Python (Python 3.14.5 in `backend/.venv`)
- Database: PostgreSQL 18.7 + `pgvector` 1.0.0 via Docker container `securerag-db` (`pgvector/pgvector:pg18`, mapped `5433 -> 5432`)
- AI: Gemini API + Sentence Transformers

## Completed Tasks
- [x] Local project folder created
- [x] Git initialized
- [x] GitHub repository created
- [x] README.md created
- [x] AGENTS.md created
- [x] Initial GitHub push completed
- [x] Initialize FastAPI backend (`backend/app/main.py`)
- [x] Add centralized settings module (`backend/app/core/config.py`) with `pydantic-settings` and `.env` path resolution
- [x] Refactor SQLAlchemy setup (`backend/app/database.py`) with `Base`, naming convention, `SessionLocal`, `get_db()`, and safe ping helper
- [x] Add `GET /health`, CORS middleware, and non-leaking global exception handler
- [x] Initialize Alembic migrations (`backend/alembic.ini`, `backend/migrations/env.py`) reading `DATABASE_URL` from settings
- [x] Add `backend/.env.example` and update `.gitignore` (`.pytest_cache/`, `uploads/`, coverage files)
- [x] Reconcile `backend/requirements.txt` with installed environment (`SQLAlchemy==2.0.59`, `greenlet`, `alembic`, `pytest`, `httpx`)
- [x] Add `backend/pyproject.toml` and smoke test suite (`backend/tests/test_foundation.py`, 6/6 passing)
- [x] Verify live PostgreSQL 18.7 connectivity, `pgvector 1.0.0` extension installed, `GET /health` returning `200`, and `alembic current` succeeding against `securerag-db`
- [x] Add initial ORM models (`organizations`, `users`, `roles`, `permissions`, `role_permissions`, `user_roles`, `audit_logs`)
- [x] Generate and verify initial Alembic migration (`9301790b22b6`, upgrade/downgrade/upgrade tested)
- [x] Implement Argon2id password hashing and strict JWT creation/validation (`backend/app/core/security.py`)
- [x] Implement auth dependencies (`get_current_user`, `require_permission`) with server-side tenant check
- [x] Implement `/api/v1/auth/register-organization`, `/api/v1/auth/register`, `/api/v1/auth/login`, `/api/v1/auth/me` with sanitized audit logging
- [x] Add auth & security test suite (`backend/tests/test_auth.py`, total 12/12 tests passing)
- [x] Initialize Next.js + TypeScript + Tailwind CSS frontend (`frontend/`) with shadcn/ui config and reusable primitives (`Button`, `Card`, `Input`, `Label`, `Badge`)
- [x] Add typed API client (`frontend/src/lib/api.ts`), `AuthProvider` context, and auth pages (`/`, `/login`, `/register`, `/dashboard`)
- [x] Verify frontend `npm run lint`, `npx tsc --noEmit`, and `npm run build` (0 errors)

## Pending Tasks (Aligned with AGENTS.md)

### Phase 1 – Project Foundation and Authentication
- [x] Verify live PostgreSQL + `pgvector` connectivity
- [x] Design initial database schema (SQLAlchemy models + Alembic migration)
- [x] Implement Argon2 password hashing and JWT authentication
- [x] Implement organization registration, user registration, and login
- [x] Initialize Next.js frontend
- [ ] Create dedicated non-superuser PostgreSQL application role for RLS enforcement (before Phase 2)

### Phase 2 – Multi-Tenancy and RBAC
- [ ] Organization isolation
- [ ] User and role management
- [ ] Document permissions
- [ ] PostgreSQL Row-Level Security

### Phase 3 – Document Upload and Processing
- [ ] PDF upload with validation and size limits
- [ ] Text extraction (PyMuPDF)
- [ ] Text chunking and metadata storage

### Phase 4 – Embeddings and Vector Database
- [ ] Embedding generation (Sentence Transformers)
- [ ] `pgvector` integration and vector index

### Phase 5 – Permission-Aware RAG Pipeline
- [ ] Semantic search with DB-enforced permission filtering
- [ ] Gemini API integration
- [ ] Answers with document and page citations
- [ ] Audit logging for chat requests

### Phase 6 – Frontend Dashboards and Chat Interface
- [ ] Auth pages and organization dashboard
- [ ] AI chat interface with citations
- [ ] Admin dashboard (users, roles, document permissions)
- [ ] Document management
- [ ] Audit log viewer

### Phase 7 – Security Testing and Deployment
- [ ] Security testing and explicit cross-tenant isolation testing
- [ ] RAG evaluation
- [ ] Docker configuration
- [ ] Cloud deployment (Vercel + Render)

## Known Issues / Limitations
- **Superuser in `.env`:** `backend/.env` connects as `postgres` (`rolsuper=True`, `rolbypassrls=True`), which bypasses PostgreSQL Row-Level Security even with `FORCE ROW LEVEL SECURITY`. A dedicated non-superuser role without `BYPASSRLS` must be configured before Phase 2.
- **Test client warning:** `starlette.testclient` emits a deprecation warning suggesting `httpx2` instead of `httpx` (tests still pass 12/12).
- **Rate limiting & token revocation:** Login rate limiting and server-side JWT revocation/refresh tokens are not yet implemented.
- **Role-tenant integrity at DB layer:** Service logic ensures users only receive roles from their own `organization_id`; add DB-level constraint/RLS enforcement in Phase 2.
- **Python 3.14.5 wheel compatibility:** `argon2-cffi`, `PyJWT`, and `email-validator` installed cleanly; verify wheels before adding ML/PDF packages (`sentence-transformers`, `torch`, `pymupdf`, `pgvector`) in later phases.
- **Frontend token storage:** Access tokens are currently stored in `localStorage` for local development; evaluate migrating to `HttpOnly`, `Secure`, `SameSite` cookies during Phase 7 security hardening.
- **Browser end-to-end check not run:** Frontend lint, typecheck, and production build passed; interactive browser testing against a running Uvicorn + Next.js server pair has not yet been executed.
- **Local service note:** A separate native Windows `postgresql-x64-18` service is running on port `5432`; SecureRAG uses the Docker container `securerag-db` mapped to port `5433`.

## Current Development Phase
Phase 1 – Project Foundation and Authentication (**complete**).

## Next Task
Start **Phase 2 – Multi-Tenancy and RBAC**:
- Create a dedicated non-superuser PostgreSQL application role (no `BYPASSRLS`) for runtime connections.
- Add PostgreSQL Row-Level Security (RLS) policies for tenant-scoped tables and enforce per-request tenant context.
- Add user management, role assignment, and permission management APIs.
- Write explicit cross-tenant isolation tests.

## Important Notes
- Follow AGENTS.md instructions.
- Never expose API keys or credentials.
- Update this file after completing every major milestone.
- Test all security-sensitive features before marking them complete.
