# Student Management System — Modular Monolith Architecture & Backend API

Production-grade **FastAPI** backend for a comprehensive Student Management System built on a **Modular Monolith** architecture with **Feature-Based Organization**, **Layered Architecture**, and clean separation of infrastructure, domain services, repositories, and external integration adapters.

Features JWT authentication, role-based access control (RBAC), academic structure & timetables, roll-call attendance, student leave approvals, parent-child linking, enterprise fees & Razorpay POS payments, Digital School Diary, real-time WebRTC Online Classrooms, Conversational AI Student Assistant with `pgvector` RAG, and an AI Personalized Learning Engine.

---

## Tech Stack & Required Versions

| Layer / Library | Required Version | Purpose |
| :--- | :--- | :--- |
| **Python Runtime** | `3.12+` (tested on `3.12.0`) | Modern asynchronous Python runtime |
| **PostgreSQL** | `16+` or `17+` (with `pgvector >= 0.7.0`) | Primary relational database with vector search |
| **fastapi** | `0.162.0` | Core asynchronous web framework |
| **uvicorn[standard]** | `0.54.0` | High-performance ASGI web server |
| **SQLAlchemy** | `2.1.6` | Database ORM (`Mapped` typed mapping style) |
| **psycopg[binary]** | `3.3.6` | PostgreSQL DBAPI 3 driver |
| **alembic** | `1.20.1` | Transactional database schema migrations |
| **pymongo** | `4.20.3` | MongoDB client for `audit_logs` collection |
| **arq** | `0.28.0` | Redis-backed async background jobs & scheduled crons |
| **logfire** | `6.2.0` | Optional OpenTelemetry tracing for FastAPI & SQLAlchemy |
| **pydantic** | `2.14.1` | Data validation and serialization (Pydantic v2) |
| **pydantic-settings** | `2.16.2` | Environment variables loading (`.env`) |
| **argon2-cffi** | `25.1.0` | Password hashing (Argon2id algorithm) |
| **PyJWT** | `2.15.1` | JWT access and restricted token signing |
| **redis** | `5.2.1` | Distributed read-through response caching & shared rate-limit store |
| **slowapi** | `0.1.10` | IP-based sliding-window API rate limiting |
| **livekit-api** | `2.0.1` | WebRTC online classroom tokens & server API |
| **razorpay** | `2.0.1` | Fee payment gateway API & webhooks |
| **reportlab** | `5.1.0` | Dynamic PDF fee receipt & report card generation |
| **email-validator** | `2.3.0` | RFC-compliant email address validation |
| **pytest** | `9.2.0` | Test runner (`tests/{unit,integration,api}/`) |
| **pytest-asyncio** | `1.4.1` | Async test fixtures & execution |
| **pytest-cov** | `7.1.0` | Code coverage reporting |
| **httpx** | `0.28.1` | Async HTTP client for test clients |

---

## Roles & Permissions Matrix

Users can **never** self-select their role. Roles are assigned strictly by the system or authorized administrators:

| Role | Created By | Capabilities |
| :--- | :--- | :--- |
| `SUPER_ADMIN` | Seed script only | System-wide configuration, create admins, seed data, view full audit logs, manage all tenants |
| `ADMIN` | Super Admin | Manage users, grades, sections, shifts, periods, calendar, admissions, fees, timetable generation, leave monitoring |
| `TEACHER` | Admin / Super Admin | Access assigned sections/classes, conduct daily roll-call attendance, review & approve/reject student leave applications, compose Digital Diary remarks, host Online Classrooms |
| `STUDENT` | Admin / Admissions | Access own learner record (`/students/me`), attendance stats, marks, submit leave applications, read Digital Diary, join Online Classrooms, chat with AI Assistant, personalized study routines |
| `PARENT` | Admin / Link Flow | Access linked children (`/parents/me/children`), view child attendance, marks, sign/acknowledge Digital Diary remarks, 1-on-1 teacher discussions, online fee payments via Razorpay |

---

## Architecture Overview & Modular Monolith Structure

The backend enforces strict **Feature-Based Organization** under `app/modules/` paired with independent infrastructure layers (`app/core/`, `app/database/`, `app/shared/`, `app/integrations/`):

```text
student-management/
├── app/
│   ├── main.py                         # FastAPI app entrypoint, middleware, exception handlers, 14 domain routers
│   ├── config.py                       # Centralized Pydantic v2 Settings loaded from .env
│   ├── dependencies.py                 # Cross-module FastAPI Depends() providers (auth, roles, current profiles)
│   │
│   ├── core/                           # Pure infrastructure (zero imports from app.modules)
│   │   ├── cache.py                    # Redis CacheService with O(1) epoch invalidation & circuit breaker
│   │   ├── constants.py                # UserRole, UserStatus, pagination bounds (DEFAULT/MAX_PAGE_SIZE)
│   │   ├── exceptions.py               # DomainException hierarchy, DB pool 503 resilience & HTTP handlers
│   │   ├── logging.py                  # Structured application logging setup
│   │   ├── middleware.py               # FastAPIRateLimitMiddleware, SecurityHeadersMiddleware, CORS, GZip
│   │   ├── rate_limit.py               # slowapi Limiter (Redis store + memory fallback) & 429 handler
│   │   └── security.py                 # Argon2id hashing, password validation, PyJWT encode/decode
│   │
│   ├── database/                       # Database engine, sessions, and transaction boundaries
│   │   ├── base.py                     # Declarative Base and TimestampMixin
│   │   ├── session.py                  # SQLAlchemy engine, SessionLocal, get_db()
│   │   └── transaction.py              # UnitOfWork and transactional() context manager
│   │
│   ├── shared/                         # Reusable domain-agnostic utilities
│   │   ├── pagination.py               # Page[T] wrapper and paginate_query()
│   │   ├── response.py                 # MessageResponse, StatusResponse
│   │   └── validators.py               # Shared currency rounding, email normalization, UUID & day helpers
│   │
│   ├── integrations/                   # External provider Adapters (isolated from domain modules)
│   │   ├── ai/                         # HuggingFaceAdapter / hf_provider (LLM & embeddings)
│   │   ├── email/                      # EmailBackend strategy (Console / SMTP / Mailtrap factory)
│   │   ├── payment/                    # RazorpayAdapter / razorpay_service
│   │   ├── pdf/                        # ReportLab fee receipt & report card PDF generators
│   │   └── video/                      # LiveKitAdapter / create_livekit_jwt WebRTC token builder
│   │
│   ├── cli/
│   │   └── provision_super_admin.py    # Initial Super Admin provisioning CLI
│   │
│   └── modules/                        # 14 Cohesive Business Domain Modules
│       ├── models.py                   # Centralized ORM model registry for SQLAlchemy & Alembic metadata
│       ├── auth/                       # Login, refresh token family rotation, invitations, password resets
│       ├── users/                      # User directory, admin & staff management
│       ├── students/                   # Student profiles, enrollments, admissions inquiry/conversion
│       ├── parents/                    # Guardian profiles, parent-child linking, Parent Portal workflows
│       ├── teachers/                   # Staff directory, subject qualifications, section allocations
│       ├── academics/                  # Academic years, grades, sections, enrollments, calendar, year rollover
│       ├── timetable/                  # Shifts, bell periods, clash-free schedules, teacher substitutions
│       ├── attendance/                 # Daily roll-call attendance, absence notifications, leave workflow
│       ├── examinations/               # Exam series, schedules, marks grading, report card generation
│       ├── fees/                       # Fee structures, student assignments, concessions, Razorpay & POS
│       ├── diary/                      # Digital School Diary entries, parent acknowledgements, 1-on-1 chat
│       ├── online_classroom/           # Live video classes, LiveKit tokens, WebSocket whiteboard & chat (`ws_handler.py`)
│       ├── ai/                         # Conversational AI Assistant (RAG) + Personalized Learning Engine
│       └── audit/                      # Immutable audit logs & sequential business ID counters
├── alembic/                            # Database schema migrations (PostgreSQL DDL)
├── scripts/                            # Benchmarking and production health verification scripts
├── tests/                              # Organized automated pytest suite (150 tests)
│   ├── unit/                           # Adapter, RAG, email strategy, and dual-intelligence unit tests
│   ├── integration/                    # DB concurrency/transaction & readiness integration tests
│   └── api/                            # FastAPI TestClient end-to-end API route tests
├── frontend/                           # Next.js portals (admin-frontend & student-portal)
├── .env.example
├── pytest.ini
├── requirements.txt
└── README.md
```

---

## Module Responsibilities & Layer Boundaries

Each module under `app/modules/<domain>/` follows a clean layered structure adapted to module complexity:

| Layer / File | Responsibility | Rules Enforced |
| :--- | :--- | :--- |
| `router.py` (`*_router.py`) | HTTP routes (`APIRouter`), query/path/body parsing, auth `Depends()`, response formatting | **Zero** business logic, **zero** raw SQLAlchemy queries, **zero** `HTTPException` throws for domain rules |
| `schemas.py` | Pydantic v2 request validation and response serialization models | **Zero** database session imports or side effects |
| `models.py` (`*_models.py`) | SQLAlchemy 2.0 `Mapped` ORM entities inheriting `app.database.base.Base` | Registered in `app/modules/models.py`; no standalone `SessionLocal()` inside ORM properties |
| `repository.py` | Encapsulated SQLAlchemy queries, eager loading (`joinedload`/`selectinload`), persistence helpers | Owns DB read/write queries; free of HTTP or business workflow orchestration |
| `service.py` (`*_service.py`) | Domain business rules, workflow coordination, cross-repository orchestration | **Zero** `fastapi.HTTPException`; raises semantic subclasses of `DomainException` |
| `app/dependencies.py` | Shared cross-module FastAPI dependencies (`get_db`, `get_current_user`, `require_roles`, `get_current_student`, `get_current_teacher`, `get_current_parent`) | Single dependency entry point avoiding cross-module circular router dependencies |

---

## Request Lifecycle

1. **Ingress & Middleware (`app/core/middleware.py`)**: Incoming HTTP requests traverse `SecurityHeadersMiddleware`, `GZipMiddleware`, `CORSMiddleware`, and `slowapi` rate-limit protection (`app/main.py`).
2. **Authentication & Authorization (`app/dependencies.py`)**: `Depends(get_current_user)`, `Depends(require_roles(...))`, or `Depends(require_admin_permission(...))` decodes JWT claims via `app.core.security.decode_token`, validates user lock/active status, and resolves domain profiles (`Teacher`, `Student`, `Parent`).
3. **Router Dispatch (`app/modules/*/router.py`)**: Pydantic v2 validates the request body and query parameters and delegates directly to the module's service layer.
4. **Service Execution (`app/modules/*/service.py`)**: Executes business rules, validates permissions/state transitions, coordinates cross-module service calls or external adapters (`app/integrations/`), and reads/persists entities via `repository.py`.
5. **Domain Exception Translation (`app/core/exceptions.py`)**: Any `DomainException` (`BadRequestError`, `UnauthorizedError`, `ForbiddenError`, `NotFoundError`, `ConflictError`, `ValidationError`, `BadGatewayError`, `ServiceUnavailableError`, `InternalServerError`) is intercepted globally by `domain_exception_handler` and serialized to JSON `{"detail": "..."}` with the matching HTTP status code and headers.
6. **Session Finalization (`app/database/session.py`)**: `get_db()` yields a scoped SQLAlchemy session, rolls back automatically on any unhandled exception, and closes safely in `finally`.

---

## Dependency Flow

Allowed import directions are strictly one-way (acyclic):

```text
  app/main.py  &  app/dependencies.py
                 │
                 ▼
  app/modules/<domain>/{router -> service -> repository -> models}
                 │                               │
                 ▼                               ▼
  app/integrations/<provider>        app/shared/ & app/database/ & app/core/
```

- **`core/`**, **`database/`**, and **`shared/`** have **zero runtime imports** from `app/modules/`.
- **Routers** depend only on `app/dependencies.py`, `app/core/constants.py`, `schemas`, and their `service` (or WS manager).
- **Services** never import FastAPI `HTTPException` or HTTP request/response types; domain failures use `app.core.exceptions.DomainException`.
- **Cross-module access** goes through explicit service functions or public ORM contracts rather than reaching into another module's internal router logic.

---

## Database Session & Transaction Management

- **Declarative Base**: All ORM models inherit from `Base` and optionally `TimestampMixin` defined in `app/database/base.py`.
- **Model Discovery**: `app/modules/models.py` imports every ORM model across all 14 modules so `Base.metadata` and `alembic/env.py` discover the full schema deterministically.
- **Request Session Lifecycle (`app/database/session.py`)**: `get_db()` manages per-request sessions with `expire_on_commit=False`, `pool_pre_ping=True`, configurable QueuePool limits (`DB_POOL_SIZE=10`, `DB_MAX_OVERFLOW=10`, `DB_POOL_TIMEOUT=10`, `DB_POOL_RECYCLE=300`), and Postgres `statement_timeout` (`DB_STATEMENT_TIMEOUT_MS=10000`), calling `db.rollback()` on exceptions before closing. Size production workers so `WEB_CONCURRENCY × (DB_POOL_SIZE + DB_MAX_OVERFLOW)` remains below PostgreSQL `max_connections`.
- **Multi-Repository Coordination (`app/database/transaction.py`)**: Complex multi-step workflows can coordinate flushes, commits, and automatic exception rollbacks using `UnitOfWork(db)` or `@contextmanager def transactional(db)`.
- **Alembic Safety**: Migrations under `alembic/` preserve all existing table names, columns, indexes, constraints, and migration revision history (`alembic current`), including additive composite performance indexes (`a1b2c3d4e5f6`).

---

## Production Resilience, Caching & Pagination Protection

- **Strict Pagination Bounds (`MAX_PAGE_SIZE = 100`)**: List and monitoring endpoints across `students`, `teachers`, `parents`, `users`, `academics/enrollments`, `attendance/leaves`, `attendance/absence-notifications`, `examinations`, and `shared/pagination.py` reject oversized limits (`> 100`) or negative offsets cleanly with HTTP `422`.
- **Redis Read-Through Caching (`app/core/cache.py`)**: `cache_service` caches high-traffic directory/reference reads across `students`, `teachers`, `parents`, `users`, `academics`, `timetable`, `fees`, and `examinations`, plus AI study session/routine ephemeral state, using atomic $O(1)$ namespace epochs invalidated automatically on every mutation. If Redis is offline, a 30-second circuit breaker bypasses cache calls transparently with zero downtime.
- **Global Rate Limiting (`app/core/rate_limit.py`)**: `FastAPIRateLimitMiddleware` enforces a global `slowapi` quota (`RATE_LIMIT_DEFAULT=300/minute`) across FastAPI `_IncludedRouter` trees backed by Redis (automatic in-memory fallback when Redis is unreachable), returning HTTP `429` with `Retry-After: 60` while exempting health probes (`/health`, `/health/ready`, `/ready`) and CORS preflight `OPTIONS`.
- **Database Pool Saturation Resilience (`app/core/exceptions.py`)**: Pool exhaustion (`SQLAlchemyTimeoutError`) and transient operational errors map cleanly to HTTP `503 Service Unavailable` with `Retry-After: 5` instead of uncaught crashes.

---

## Design Patterns Used

| Pattern | Where Applied | Purpose |
| :--- | :--- | :--- |
| **Repository Pattern** | `app/modules/*/repository.py` | Isolates SQLAlchemy queries and eager-loading strategies from domain business logic |
| **Service Layer Pattern** | `app/modules/*/service.py` | Centralizes business rules, invariant validation, and workflow orchestration |
| **Dependency Injection** | `app/dependencies.py` + FastAPI `Depends()` | Injects DB sessions, authenticated users, role guards, and resolved actor profiles cleanly |
| **Unit of Work** | `app/database/transaction.py` (`UnitOfWork`, `transactional`) | Provides atomic commit/rollback transaction boundaries across multi-repository operations |
| **Adapter Pattern** | `app/integrations/{ai,payment,video,pdf}/` | Wraps Razorpay, LiveKit, HuggingFace, and ReportLab behind domain-agnostic internal APIs |
| **Strategy Pattern** | `app/integrations/email/service.py` (`EmailBackend`, `ConsoleEmailBackend`, `SMTPEmailBackend`) | Interchanges email delivery transport via configuration without altering auth/user callers |
| **Factory Pattern** | `get_email_backend()`, `require_roles()`, `require_admin_permission()` | Dynamically constructs transport backends and role/permission dependencies at startup or runtime |

---

## Core Feature Modules & API Reference (`/api/v1`)

1. **Authentication & Security (`/api/v1/auth`)**: Multi-identifier login (email, `student_code`, `employee_code`), constant-time dummy Argon2id verification against timing attacks, 15-minute brute-force lockout after 5 failures, `httpOnly`/`SameSite=Strict` cookie refresh token family rotation.
2. **Users (`/api/v1/users`)**: User lifecycle, role assignments, active/suspended/locked status management, granular admin permissions.
3. **Students & Admissions (`/api/v1/students`, `/api/v1/admissions`)**: Learner records, guardians, section enrollments, inquiry-to-admission conversion workflow.
4. **Parents (`/api/v1/parents`)**: Parent profiles, parent-student verification links, child overview, attendance, marks, timetable, and fee views.
5. **Teachers (`/api/v1/teachers`)**: Faculty directory, subject qualifications, class-teacher & subject-teacher section allocations.
6. **Academics (`/api/v1/academics`)**: `AcademicYear -> Grade -> Section` hierarchy, enrollments, school holidays/calendar, and year rollover.
7. **Timetable (`/api/v1/timetable`)**: Shifts, bell periods, clash detection (double-booked teacher/slot checks), published timetables, and teacher substitutions.
8. **Attendance & Leaves (`/api/v1/attendance`, `/api/v1/leaves`)**: Roll-call submission (`PRESENT`, `ABSENT`, `LATE`, `EXCUSED`), automated absence notifications, and student/parent leave approvals.
9. **Examinations (`/api/v1/examinations`)**: Exam series, schedules, marks entry, grade computation, and ReportLab PDF report card exports.
10. **Fees & POS (`/api/v1/fees`)**: Fee structures, term installments, concessions, Razorpay online payment orders & HMAC webhook verification, POS counter collection, and PDF receipts.
11. **Digital School Diary (`/api/v1/diary`)**: Targeted teacher notes/homework, student read receipts, parent signatures, and 1-on-1 teacher-parent conversation threads.
12. **Online Classroom (`/api/v1/online-classes`)**: LiveKit WebRTC meeting tokens (Teacher/Student/Admin Observer) and WebSocket hub (`/feed/ws`, `/{class_id}/ws`) for whiteboard sync, waiting room, polls, hand raises, and chat.
13. **AI Student Assistant & Personalized Learning (`/api/v1/student/assistant`, `/api/v1/students/me/learning-assistant`)**: HuggingFace Qwen 2.5 SSE streaming chat, 10 school database tools, `pgvector` semantic RAG, topic mastery tracking, study planners, Pomodoro focus sessions, and practice quizzes.
14. **Audit & ID Sequences (`/api/v1/audit`)**: Operational audit trail stored in MongoDB (`student_mgmt.audit_logs`, with `MONGODB_ENABLED=true`) and transactional sequential business ID generator (`id_sequences` in PostgreSQL).

---

## How to Add a New Module

1. **Create the module directory**: Add `app/modules/<module_name>/` containing:
   - `__init__.py` (export `router`)
   - `models.py` (SQLAlchemy models inheriting `Base` and `TimestampMixin` from `app.database.base`)
   - `schemas.py` (Pydantic v2 request/response schemas)
   - `repository.py` (SQLAlchemy queries taking `db: Session`)
   - `service.py` (Business logic raising subclasses of `app.core.exceptions.DomainException`)
   - `router.py` (Thin `APIRouter` endpoints using `app.dependencies`)
2. **Register ORM models**: Import all new SQLAlchemy model classes in `app/modules/models.py` so Alembic and SQLAlchemy metadata discover them.
3. **Mount the router**: Import `module_name` in `app/main.py` and register `app.include_router(module_name.router, prefix="/api/v1")`.
4. **Add database migration (if new tables/columns)**: Run `./venv/bin/alembic revision --autogenerate -m "<description>"` and inspect the migration script before applying `./venv/bin/alembic upgrade head`.
5. **Add tests**: Place unit tests in `tests/unit/`, integration tests in `tests/integration/`, and FastAPI endpoint tests in `tests/api/`.

---

## Local Setup & Quickstart

### 1. Prerequisites
- Python `3.12+`
- PostgreSQL `16+` running on `localhost:5432` with `pgvector` extension

### 2. Database Setup
```bash
psql -U postgres -h localhost -c "CREATE DATABASE student_mgmt;"
psql -U postgres -h localhost -d student_mgmt -c "CREATE EXTENSION IF NOT EXISTS vector;"
```

### 3. Virtual Environment & Dependencies
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 4. Environment Configuration
```bash
cp .env.example .env
# Configure DATABASE_URL, JWT_SECRET, EMAIL_*, RAZORPAY_*, LIVEKIT_*, HUGGINGFACE_API_TOKEN
```

### 5. Run Database Migrations
```bash
./venv/bin/alembic upgrade head
```

### 6. Provision Initial Super Admin
```bash
PYTHONPATH=. ./venv/bin/python app/cli/provision_super_admin.py
```

### 7. Start the Backend Server
```bash
./venv/bin/uvicorn app.main:app --reload --port 8000
```
- **Swagger UI:** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- **ReDoc:** [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc)
- **Health Check:** [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)

---

## Testing Instructions

`pytest.ini` configures `pythonpath = .` so tests run directly from the project root without extra environment variables:

```bash
# Run full suite (unit + integration + api)
./venv/bin/pytest tests/ -q

# Run by layer
./venv/bin/pytest tests/unit -q
./venv/bin/pytest tests/integration -q
./venv/bin/pytest tests/api -q

# Run with coverage
./venv/bin/pytest tests/ --cov=app --cov-report=term-missing
```

---

## Security & Architecture Checklist

- [x] **Modular Monolith Boundaries:** 14 self-contained domain modules under `app/modules/` with clean unidirectional dependencies.
- [x] **Layered Separation:** Thin routers (`HTTP` only), centralized services (`DomainException` only), and dedicated repositories (SQLAlchemy queries).
- [x] **Argon2id Password Hashing:** Salted, memory-hard hashing with constant-time dummy verification.
- [x] **No Plaintext Sensitive Tokens:** Invites, refresh tokens, and password reset tokens stored strictly as SHA-256 hashes.
- [x] **Token Family Reuse Detection:** Intercepts stolen token reuse and immediately invalidates all active sessions in the family.
- [x] **Cookie Hardening:** `httpOnly=True`, `SameSite=Strict`, with `secure` toggle for production HTTPS.
- [x] **Transaction Safety:** Explicit `db.rollback()` inside `get_db()` plus `UnitOfWork` / `transactional()` for multi-repository commits.
- [x] **N+1 Query Prevention:** Queries use `selectinload` and `joinedload` for single-query relationship retrieval.
- [x] **Context-Derived RBAC:** Class Teacher authorization resolves dynamically from database assignments.
- [x] **Pagination Caps & Pool Guardrails:** `le=100` enforced across list endpoints, QueuePool + Postgres `statement_timeout` bounds, and `503` pool-busy handling.
- [x] **Redis Read-Through Cache & Global Rate Limiting:** $O(1)$ epoch namespace invalidation with offline circuit-breaker fallback + global `slowapi` rate limiting (`429` + `Retry-After`).
- [x] **Comprehensive Audit Trail:** Operational audit logging in MongoDB (`student_mgmt.audit_logs`) and `attendance_audit_history` in PostgreSQL.


# Run in foreground (Ctrl+C to stop)
`~/.local/redis/bin/redis-server --port 6379`

 `./venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload`