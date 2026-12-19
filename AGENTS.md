# AGENTS.md – SecureRAG

## 1. Project Overview

Project Name: SecureRAG

Project Type: Permission-Aware Multi-Tenant RAG SaaS

Description:

SecureRAG is an AI-powered enterprise knowledge assistant that allows multiple organizations to upload their internal documents and ask questions using Retrieval-Augmented Generation (RAG).

The platform must ensure that users can only retrieve information from documents they are authorized to access.

The primary focus is:
- Multi-tenant architecture
- Secure document access
- Role-Based Access Control (RBAC)
- Permission-aware retrieval
- AI-powered question answering
- Document citations
- Audit logging

This project should be developed as a practical, production-oriented SaaS application.

## 2. Technology Stack

### Frontend
- Next.js
- React
- TypeScript
- Tailwind CSS
- shadcn/ui

### Backend
- Python
- FastAPI
- SQLAlchemy
- Pydantic

### Database
- PostgreSQL
- pgvector

### AI and RAG
- Gemini API for LLM responses
- Sentence Transformers for embeddings
- PyMuPDF for PDF text extraction
- Custom Python RAG pipeline

### Authentication and Security
- JWT authentication
- Argon2 password hashing
- Role-Based Access Control
- PostgreSQL Row-Level Security
- Tenant-level data isolation

### Development and Deployment
- Git
- GitHub
- Docker
- Vercel for frontend
- Render for backend

## 3. Project Architecture

Maintain separate frontend and backend applications.

Expected structure:

SecureRAG/
├── frontend/
├── backend/
├── docs/
├── README.md
├── AGENTS.md
└── PROJECT_STATUS.md

Frontend responsibilities:
- User authentication interfaces
- Organization dashboard
- Document management
- AI chat interface
- Admin dashboard
- Role and permission management
- Audit log interface

Backend responsibilities:
- Authentication and authorization
- Organization management
- User and role management
- Document upload and processing
- Embedding generation
- Vector similarity search
- Permission-aware RAG
- AI response generation
- Audit logging

## 4. Core Functional Requirements

### A. Multi-Tenancy

- Multiple organizations must use the same application.
- Every organization must have isolated data.
- Every user must belong to an organization.
- Users must never access another organization's documents or records.
- Tenant identity must be derived from authenticated server-side identity, not trusted from arbitrary client input.

### B. Authentication

- Implement user registration and login.
- Securely hash passwords using Argon2.
- Use JWT for authentication.
- Validate tokens on protected endpoints.
- Never store plain-text passwords.

### C. Role-Based Access Control

Initial roles:
- Organization Admin
- HR
- Finance
- Employee

Admins should be able to manage users, roles and document permissions.

Do not rely on frontend visibility to enforce permissions. Authorization must be enforced on the backend.

### D. Document Management

- Support PDF upload initially.
- Extract text using PyMuPDF.
- Divide text into meaningful chunks.
- Generate embeddings.
- Store document metadata, chunks and embeddings.
- Associate every document with its organization.
- Support document-level permissions.

### E. Permission-Aware RAG

The RAG pipeline must follow this sequence:

1. Authenticate the user.
2. Identify the user's organization and roles.
3. Generate an embedding for the question.
4. Search relevant document chunks.
5. Enforce organization and document access restrictions inside the retrieval query.
6. Send only authorized chunks to the LLM.
7. Generate an answer.
8. Return relevant source document and page citations.

Never retrieve unauthorized content and then depend only on application-side filtering.

Never expose unauthorized chunks to the LLM, frontend, logs or error messages.

### F. Audit Logging

Track important events:
- Login attempts
- Document uploads
- Document access
- Permission changes
- User management actions
- Chat requests

Avoid logging passwords, tokens or sensitive document contents.

## 5. Database Design

Expected initial entities:

- organizations
- users
- roles
- permissions
- role_permissions
- documents
- document_permissions
- document_chunks
- chat_sessions
- chat_messages
- audit_logs

Define appropriate:
- Primary keys
- Foreign keys
- Unique constraints
- Indexes
- Cascading rules

Every tenant-owned record must have a clear organization association where appropriate.

Use migrations for schema changes. Do not modify production database schemas manually.

## 6. Coding Rules

- Write clean, readable and modular code.
- Use meaningful variable and function names.
- Follow proper separation of concerns.
- Use environment variables for secrets and configuration.
- Never hardcode API keys or passwords.
- Validate all incoming user input.
- Handle errors properly.
- Avoid unnecessary dependencies.
- Avoid duplicate code.
- Write reusable components and functions.
- Add comments where logic is complex.
- Use type hints in Python and TypeScript types in frontend code.

## 7. Security Rules

Security is a primary requirement, not an optional feature.

- Enforce tenant isolation on every relevant backend operation.
- Enforce authorization before accessing protected resources.
- Use PostgreSQL RLS as an additional security layer.
- Never trust organization IDs or roles supplied by the frontend without server-side verification.
- Prevent insecure direct object reference vulnerabilities.
- Validate uploaded files and enforce file size limits.
- Do not expose internal stack traces or secrets.
- Protect API endpoints against unauthorized access.
- Test cross-tenant access explicitly.

## 8. AI Coding Agent Instructions

Before making changes:

1. Read this AGENTS.md file.
2. Read README.md.
3. Read PROJECT_STATUS.md.
4. Inspect the existing project structure.
5. Inspect relevant existing code before modifying it.
6. Check the current Git status.

During development:

- Work in small, understandable phases.
- Do not implement the entire application in one attempt.
- Do not overwrite existing working code unnecessarily.
- Do not delete files without explaining why.
- Do not introduce technologies outside the agreed stack without approval.
- Explain important architectural decisions.
- Report files created or modified.
- Provide commands to run and test the implementation.

After completing a task:

- Run relevant tests.
- Report any failing tests honestly.
- Update PROJECT_STATUS.md.
- Explain what was implemented.
- Mention known limitations and the next recommended task.

Do not claim a feature is complete unless it has been implemented and tested.

## 9. Development Phases

Phase 1: Project foundation and authentication

Phase 2: Multi-tenancy and RBAC

Phase 3: Document upload and processing

Phase 4: Embeddings and vector database

Phase 5: Permission-aware RAG pipeline

Phase 6: Frontend dashboards and chat interface

Phase 7: Security testing and deployment

Complete and verify each phase before moving to the next.

## 10. Important Development Principle

The goal is not just to generate code quickly.

The goal is to build a secure, understandable, maintainable and demonstrable SaaS application.

Prioritize correctness, tenant isolation, authorization and testing over unnecessary complexity.

Do not start implementing a new phase until the existing phase has been reviewed and its completion criteria have been verified.