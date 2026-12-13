---

description: "Actionable, dependency-ordered task list for BodyShift MVP implementation across MoSCoW Waves 1–3"
---

# Tasks: BodyShift — Unified Shift Scheduling, Swap, Chat & Time-Tracking Platform

**Input**: Design documents from `/specs/001-bodyshift-mvp/`  
**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/openapi.yaml`, `contracts/realtime-and-external-interfaces.md`, `quickstart.md`, and `/.specify/memory/constitution.md` (v1.2.0)

**Tests**: Automated tests are **mandatory** per Constitution Principle IX (`pytest` unit tests for Danish labour-law/competency rules, `.ics` & `salary.dk` CSV exporters, AST 3-layer boundary test, OpenAPI 3.0.3 contract parity test, WebSocket integration tests, and `401`/`403`/GDPR revocation security tests). Test-first (TDD) is optional, but no task is complete while its tests fail.

**Organization**: Tasks are grouped by user story (`US-01`–`US-19`) and ordered into the three MoSCoW delivery waves from `constitution.md` Principle I and `plan.md` Section 7:
- **Wave 1A (Must Have)**: Foundation + `US-01`–`US-07` (Access, GDPR Profiles, Unavailability, Draft Planner, Labour-Law Engine, SSOT Publish, Mobile Schedule & `.ics` Sync)
- **Wave 1B (Must Have)**: `US-10`–`US-16` (Pre-Validated Swaps, 1-Click Manager Approval, Acute Sickness, Urgent Release, Contextual Shift Chat, Announcement Board, 1-to-1/Group Chat & Quiet-Mode Web Push)
- **Wave 1C (Must Have)**: `US-18`–`US-19` (Active Clock-In/Out, Deviations, Manager Time Control & `salary.dk` CSV Export)
- **Wave 2 (Should Have)**: `US-08`, `US-09` (Multi-Week Shift Templates, Live Norm/Budget Tracker & Consolidated Absence Approval Calendar)
- **Wave 3 (Could Have)**: `US-17` (Shift-Type Checklists & Handover Notes) + Polish & Final Exam Deliverables (`D2`, `D3`, `D8`, `D9`)

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: Canonical user story identifier from `spec.md` (`[US-01]` through `[US-19]`); omitted in Setup, Foundational, and Polish phases
- All file paths are relative to the repository root (`backend/`, `frontend/`, `docs/`, `specs/001-bodyshift-mvp/`)
- All engineering artefacts and code identifiers are in **English**; all user-facing UI text, Danish validation messages, status labels, notifications, and CSV/ICS text are in **Danish** (Principle II)

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Initialize repository layout, environment templates, 4-service Docker Compose topology, and Python/React project configurations so the container stack builds cleanly.

- [X] T001 Create repository directory skeleton (`backend/src/bodyshift/{presentation,business,data}`, `backend/tests/{architecture,unit/rules,unit/exporters,contract,integration,security}`, `frontend/{public,src/{api,context,components,pages}}`, `docs/`) and initialize `docs/prompt-log.md` (`D9`, Principle X) so key prompts and model choices are logged throughout development per `plan.md` Section 3
- [X] T002 [P] Create `.gitignore` (ignoring `.env`, `.venv/`, `__pycache__/`, `.pytest_cache/`, `frontend/node_modules/`, `frontend/dist/`, `*.dump`) and `.env.example` documenting `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `DATABASE_URL`, `SESSION_COOKIE_SECURE`, `VAPID_PUBLIC_KEY` (blank), `VAPID_PRIVATE_KEY` (blank), `VAPID_SUBJECT`, and `SEED_DEV_PASSWORD`
- [X] T003 [P] Create `backend/pyproject.toml` configured for Python `3.13`, `FastAPI`, `Uvicorn[standard]`, `Pydantic>=2`, `psycopg[binary]>=3.2`, `psycopg_pool`, `pwdlib[argon2]`, `pywebpush`, `cryptography`, `pytest`, `pytest-asyncio`, `httpx`, `pyyaml`, and `ruff`
- [X] T004 [P] Create `backend/Dockerfile` based on `python:3.13-slim` installing project dependencies and running `uvicorn bodyshift.main:app --host 0.0.0.0 --port 8000`
- [X] T005 [P] Initialize frontend React + TypeScript + Vite + Tailwind CSS project in `frontend/package.json`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, `frontend/tailwind.config.ts`, `frontend/postcss.config.js`, and `frontend/index.html` (with `lang="da"` and PWA manifest link)
- [X] T006 [P] Create Danish installable PWA metadata in `frontend/public/manifest.webmanifest` (`name: "BodyShift"`, `lang: "da"`, `display: "standalone"`) and W3C Web Push Service Worker in `frontend/public/sw.js` handling `push` JSON payloads (`title`, `body`, `tag`, `url`) and `notificationclick` navigation
- [X] T007 [P] Create `frontend/nginx.conf` (SPA fallback, `/api/` HTTP proxy to `http://backend:8000`, `/ws` WebSocket upgrade proxy to `http://backend:8000/ws`) and multi-stage `frontend/Dockerfile` (`node:22-alpine` build → `nginx:1.27-alpine` runtime)
- [X] T008 Create root `docker-compose.yml` defining `db` (`postgres:17-alpine`, named volume `bodyshift_pgdata`, `pg_isready -U bodyshift -d bodyshift` healthcheck, unexposed port `5432`), `backend` (`depends_on: db: condition: service_healthy`, internal port `8000`, local-only dev fallbacks), `frontend` (`8080:80`, depends on `backend`), and `swagger-ui` (`swaggerapi/swagger-ui`, `8081:8080`, mounting `specs/001-bodyshift-mvp/contracts/openapi.yaml`) on `bodyshift_internal` bridge network

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core three-layer infrastructure, full PostgreSQL 17 schema and seed data, `HttpOnly` cookie session auth/RBAC middleware, WebSocket gateway, in-app notification infrastructure, and frontend shell that MUST exist before user story implementation begins.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T009 Implement environment configuration loader in `backend/src/bodyshift/config.py` (reading `DATABASE_URL`, `SESSION_COOKIE_NAME="bodyshift_session"`, `SESSION_COOKIE_SECURE`, `SESSION_TTL_DAYS=7`, `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`, `SEED_DEV_PASSWORD`, `STORE_TIMEZONE="Europe/Copenhagen"`)
- [X] T010 Create idempotent PostgreSQL 17 schema DDL in `backend/src/bodyshift/data/sql/001_schema.sql` defining all 31 tables and indexes verbatim from `data-model.md`: `store_settings` (`id SMALLINT PRIMARY KEY CHECK (id = 1)`, `supplement_* >= 0`, `weekly_wage_budget_dkk >= 0`), `store_opening_hours` (`weekday BETWEEN 0 AND 6`, `closes_at > opens_at`), `employees` (NO phone column; `char_length(trim(full_name)) >= 2`, `email UNIQUE` + `uq_employees_email_lower ON (LOWER(email))`, `role IN ('BUTIKSCHEF', 'BUTIKSMEDARBEJDER')`, `contract_weekly_hours > 0 AND contract_weekly_hours <= 48`, `hourly_wage_dkk >= 0`, `is_active DEFAULT TRUE`, `must_change_password DEFAULT TRUE`, `calendar_token UNIQUE NULL`), `employee_competencies` (`competency IN ('AABNE_LUKKEANSVARLIG', 'ERFAREN', 'NYANSAT')`), `sessions` (`idx_sessions_employee_id`), `shift_types`, `planning_periods` (`end_date >= start_date`, `status IN ('OPEN_FOR_WISHES', 'LOCKED', 'PUBLISHED')`), `unavailability_records` (`record_type IN ('UTILGAENGELIGHED', 'FERIEOENSKE')`, `ends_at > starts_at`, `status IN ('REGISTRERET', 'AFVENTER', 'GODKENDT', 'AFVIST')`), `schedules` (`end_date >= start_date`, `status IN ('KLADDE', 'UDGIVET')`), `shifts` (`ends_at > starts_at`, `break_minutes >= 0 AND break_minutes < 240`, `open_status IN ('NONE', 'LEDIG_VAGT', 'LEDIG_GRUNDET_SYGDOM')`, `version >= 1`, `ON DELETE RESTRICT` on `employee_id`, indexes `idx_shifts_employee_starts_at`, `idx_shifts_schedule_date`, `idx_shifts_open_status`), `shift_assignment_tombstones`, `compliance_overrides` (`context_type IN ('SHIFT_SAVE', 'SCHEDULE_PUBLISH', 'SWAP_APPROVAL')`, `char_length(trim(justification)) >= 5`), `shift_change_confirmations` (`reason_type IN ('EMERGENCY_OVERRIDE', 'SHORT_NOTICE_EDIT')`, `new_ends_at > new_starts_at`, `status IN ('AFVENTER_MEDARBEJDER', 'ACCEPTERET', 'AFVIST')`, index `idx_shift_change_confirmations_employee_status`), `shift_templates` (`weeks_count IN (1, 2, 4)`), `shift_template_items` (`week_offset BETWEEN 0 AND 3`, `weekday BETWEEN 0 AND 6`), `swap_requests` (`request_type IN ('DIRECT_SWAP_1_TO_1', 'DIRECT_HANDOVER', 'OPEN_SHIFT_CLAIM', 'SICK_SHIFT_CLAIM')`, `status IN ('AFVENTER_KOLLEGA', 'AFVENTER_CHEF', 'GODKENDT', 'AFVIST_KOLLEGA', 'AFVIST_CHEF', 'UDLOEBET', 'ANNULLERET')`), `sick_reports`, `chat_threads` (`thread_type IN ('SHIFT', 'STORE_GROUP', 'DIRECT_1_TO_1')`), `chat_thread_members`, `chat_messages` (`char_length(trim(body)) BETWEEN 1 AND 2000`, `message_kind IN ('TEXT', 'SHIFT_TAKEOVER_REQUEST', 'SYSTEM_EVENT')`, `idx_chat_messages_thread_created`), `announcements` (`target_audience IN ('ALL', 'AABNE_LUKKEANSVARLIG', 'ERFAREN', 'NYANSAT')`), `announcement_read_receipts`, `notifications` (`category IN ('CRITICAL_SHIFT', 'SWAP_AND_SICK', 'ANNOUNCEMENT', 'GROUP_CHAT', 'DIRECT_CHAT', 'TIME_AND_PAYROLL')`), `notification_preferences`, `push_subscriptions`, `checklist_templates`, `checklist_completions`, `handover_notes` (`char_length(trim(note_body)) BETWEEN 1 AND 1000`), `time_entries` (`pay_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'`, `clock_out_at IS NULL OR clock_out_at > clock_in_at`, `break_minutes >= 0`, `status IN ('REGISTRERET', 'AFVENTER_GODKENDELSE', 'GODKENDT', 'AFVIST_RETUR')`, `approval_source IN ('AUTO_WITHIN_5M', 'MANAGER_APPROVED')`, partial unique index `uq_time_entries_single_open_clockin` on `(employee_id) WHERE clock_out_at IS NULL`, `ON DELETE RESTRICT` on `employee_id`/`shift_id`), `time_entry_audit_logs`, and `payroll_exports`
- [X] T011 Implement PostgreSQL connection pool, schema runner, health probe, and DB-error translation in `backend/src/bodyshift/data/db.py`, plain-Python persistence dataclasses (zero upward imports) in `backend/src/bodyshift/data/records.py`, and transactional `UnitOfWork` context manager in `backend/src/bodyshift/data/uow.py`
- [X] T012 [P] Define pure domain exceptions (zero FastAPI/HTTP/psycopg imports: `UnauthorizedError`, `PasswordChangeRequiredError`, `ForbiddenError`, `NotFoundError`, `ConflictError`, `ComplianceViolationError`, `ValidationError`, `DatabaseUnavailableError`) in `backend/src/bodyshift/business/exceptions.py`
- [X] T013 [P] Implement `SessionRepository` (`create_session`, `get_session_with_employee_by_hash`, `delete_session`, `delete_sessions_for_employee`) in `backend/src/bodyshift/data/repositories/session_repo.py` and `StoreSettingsRepository` (`get_settings`, `update_settings`, `save_vapid_keys`, `get_opening_hours`, `update_opening_hours`, `list_shift_types`) in `backend/src/bodyshift/data/repositories/store_settings_repo.py`
- [X] T014 [P] Implement `NotificationRepository` (`create_notifications`, `list_for_employee`, `count_unread`, `mark_read`, `get_or_create_preferences`, `update_preferences`, `save_push_subscription`, `list_push_subscriptions`, `delete_push_subscription_by_endpoint`, `delete_push_subscriptions_for_employee`) in `backend/src/bodyshift/data/repositories/notification_repo.py`
- [X] T015 Implement `HealthService` (wrapping DB connectivity probe so `presentation` never bypasses `business` to call `data/db.py`) in `backend/src/bodyshift/business/services/health_service.py`, core `StoreSettingsService` (read/update opening hours, shift types, supplement rates, wage budget, and ephemeral ECDSA P-256 VAPID keypair auto-generation into `store_settings` when env vars are unset) in `backend/src/bodyshift/business/services/store_settings_service.py`, and core `NotificationService` (in-app persistence + real-time event emission hook) in `backend/src/bodyshift/business/services/notification_service.py`
- [X] T016 Implement Danish exception-to-HTTP-JSON mapper (`401`, `403`, `404`, `409 ComplianceConflictError`, `422`, `503 ServiceUnavailable503` with exact Danish messages from `contracts/openapi.yaml`) in `backend/src/bodyshift/presentation/errors.py`, shared base DTOs (`ErrorResponse`, `RoleEnum`, `CompetencyEnum`, `ComplianceWarning`, `ComplianceConflictError`, `OverrideInput`) in `backend/src/bodyshift/presentation/schemas/common.py`, and two-stage RBAC dependencies (`get_current_user` → `401`, `require_active_password` → `403 PASSWORD_CHANGE_REQUIRED`, `require_manager` → `403 FORBIDDEN_ROLE`) in `backend/src/bodyshift/presentation/deps.py`
- [X] T017 Implement in-memory `ConnectionManager` (socket tracking by `employee_id`, JSON envelope broadcast, `revoke_employee` sending `session.revoked` + closing with code `4401`) in `backend/src/bodyshift/presentation/ws/manager.py` and cookie-authenticated `/ws` router (rejecting query-string tokens, closing `4401`/`4403`) in `backend/src/bodyshift/presentation/ws/router.py`
- [X] T018 Implement `/api/v1/health` route (calling `HealthService`) in `backend/src/bodyshift/presentation/api/routes/health.py`, `/api/v1/store-settings` (`GET`, `PUT`) route in `backend/src/bodyshift/presentation/api/routes/store_settings.py`, and FastAPI app bootstrap (`openapi_version="3.0.3"`, lifespan pool/schema/seed/VAPID init, router registration) in `backend/src/bodyshift/main.py`
- [X] T019 Implement idempotent Frederiksberg Centret store seed runner in `backend/src/bodyshift/data/seed.py` populating `store_settings`, `store_opening_hours` (Mon–Fri `10:00–19:00`, Sat–Sun `10:00–16:30`), 4 `shift_types` (`Åbnevagt`, `Mellemvagt`, `Lukkevagt`, `Vareopfyldning`), checklist templates, store group chat thread, 5 demo accounts (`anna@bodyshift.dk`, `jasmina@bodyshift.dk`, `freja@bodyshift.dk`, `maja@bodyshift.dk`, `sofie@bodyshift.dk` with `Argon2id` hashes and `must_change_password=FALSE`), published current-month schedule, draft next-month schedule + open planning period + Freja CBS exam unavailability, sample pending swap + shift chat thread, sample announcement + partial read receipts, and approved + pending-deviation time entries
- [X] T020 [P] Create AST 3-layer boundary verifier (`presentation → business → data` strictly downward without layer skipping: banning `presentation` imports of `bodyshift.data`, banning `business` imports of `fastapi`/`psycopg`/`bodyshift.presentation`, and banning `data` imports of `bodyshift.business`/`bodyshift.presentation`, with only composition root `main.py` wiring layers) in `backend/tests/architecture/test_layer_boundaries.py` and shared `pytest` fixtures (test DB schema/seed reset, `httpx.AsyncClient` ASGI client, cookie login helpers) in `backend/tests/conftest.py`
- [X] T021 [P] Implement frontend typed `/api/v1` client (`credentials: 'include'`, Danish `503`/network outage handling without clearing unsaved form state) in `frontend/src/api/client.ts`, same-origin `/ws` hook (handling `session.revoked` immediate logout) in `frontend/src/api/useWebSocket.ts`, `AuthContext` in `frontend/src/context/AuthContext.tsx`, `NotificationContext` in `frontend/src/context/NotificationContext.tsx`, Danish `ConnectionBanner` in `frontend/src/components/ConnectionBanner.tsx`, and responsive mobile bottom-nav / desktop manager sidebar shell in `frontend/src/components/AppShell.tsx` and `frontend/src/App.tsx`

**Checkpoint**: Foundation ready — `docker compose up` starts all 4 containers, `/api/v1/health` returns `200`, `test_layer_boundaries.py` passes, and user story implementation can now begin.

---

## Phase 3 [Wave 1A]: User Story US-01 — Administrere medarbejderprofiler, normtimer og kompetencer (Priority: P1) 🎯 MVP

**Goal**: Enable *Butikschef* to create, view, edit, reset passwords for, and immediately deactivate employee profiles (with contract norms, base hourly wage, and competencies *Åbne-/lukkeansvarlig*, *Erfaren*, *Nyansat*) without collecting private phone numbers, revoking active sessions/WebSockets/`.ics` tokens instantly while preserving historical shift and time data.

**Independent Test**: Sign in as *Butikschef* (`anna@bodyshift.dk`), create and edit an employee with all three competencies and verify a one-time temporary password is shown once; verify a *Butiksmedarbejder* receives `403 Forbidden` on staff mutations; deactivate the employee while signed in and confirm HTTP/WS/`.ics` access is revoked immediately while historical records stay intact.

### Implementation for User Story US-01

- [X] T022 [P] [US-01] Implement `EmployeeRepository` (`list_all_with_competencies`, `get_by_id`, `get_by_email`, `create_employee`, `update_employee`, `replace_competencies`, `set_password_hash`, `count_active_managers`, `deactivate_employee`, `update_calendar_token`) in `backend/src/bodyshift/data/repositories/employee_repo.py` enforcing `employees` constraints (no phone column, lowercase `email`, `role IN ('BUTIKSCHEF', 'BUTIKSMEDARBEJDER')`, `contract_weekly_hours > 0 AND <= 48`, `hourly_wage_dkk >= 0`) and executing atomic multi-table offboarding SQL inside `deactivate_employee` (`is_active=FALSE`, `deactivated_at=NOW()`, `calendar_token=NULL`, deleting `sessions`/`push_subscriptions`, cancelling pending `swap_requests`, and unassigning future `shifts` directly against `001_schema.sql` without depending on later-phase repositories)
- [X] T023 [P] [US-01] Create Pydantic DTOs (`EmployeeColleagueSummary` strictly omitting wages/phone/email, `EmployeeManagerDetail`, `EmployeeCreateRequest`, `EmployeeUpdateRequest`, `EmployeeCreateResponse`, `PasswordResetResponse`) in `backend/src/bodyshift/presentation/schemas/employees.py`
- [X] T024 [US-01] Implement `EmployeeService` in `backend/src/bodyshift/business/services/employee_service.py` handling employee CRUD, one-time temporary password generation (`Argon2id` hash + `must_change_password=TRUE`), manager password reset, duplicate-email `409 Conflict`, guard blocking deactivation of the last remaining active `BUTIKSCHEF` (`409 Conflict`), and atomic deactivation (`is_active=FALSE`, `deactivated_at=NOW()`, `calendar_token=NULL`, deleting `sessions` and `push_subscriptions`, cancelling pending `swap_requests`, unassigning future shifts, preserving historical rows, and triggering WebSocket revocation callback)
- [X] T025 [US-01] Implement `/api/v1/employees` (`GET` role-tailored directory, `POST` `201`), `/api/v1/employees/{employee_id}` (`PATCH`), `/api/v1/employees/{employee_id}/deactivate` (`POST`), and `/api/v1/employees/{employee_id}/reset-password` (`POST`) in `backend/src/bodyshift/presentation/api/routes/employees.py` and register router in `backend/src/bodyshift/main.py`
- [X] T026 [US-01] Build Danish staff administration page (list, create/edit modal with competency checkboxes *Åbne-/lukkeansvarlig* / *Erfaren* / *Nyansat*, one-time temporary password banner, reset-password action, and confirmable *Deaktivér profil* button) in `frontend/src/pages/MedarbejderePage.tsx` and wire route `/medarbejdere` (visible only to `BUTIKSCHEF`) in `frontend/src/App.tsx`

### Tests for User Story US-01

- [X] T027 [US-01] Add integration tests for employee CRUD, duplicate email `409`, temporary password generation/reset, `BUTIKSMEDARBEJDER` `403` denial, `409 Conflict` guard blocking deactivation of the sole remaining active `BUTIKSCHEF`, and immediate deactivation state revocation (sessions deleted, `calendar_token IS NULL`, WS close `4401`, pending swaps cancelled, future shifts unassigned, historical shift preservation — using direct session fixture before `T030`; full `/auth/login` HTTP `401` and `.ics` HTTP `404` revocation verified in `T032`, `T066`, and `T135`) in `backend/tests/integration/test_auth_employees.py`

**Checkpoint**: User Story `US-01` is independently functional and tested.

---

## Phase 4 [Wave 1A]: User Story US-02 — Sikker adgang til egen arbejdsprofil uden deling af privat telefonnummer (Priority: P1) 🎯 MVP

**Goal**: Provide active employees and managers secure login via `HttpOnly; SameSite=Lax` PostgreSQL sessions, mandatory first-login password change after temporary password issuance, Danish error feedback on invalid/deactivated logins, and a GDPR-safe colleague directory with zero phone numbers or colleague wages.

**Independent Test**: Sign in on a mobile viewport (`375×812`) with an active employee account and verify access to personal profile and colleague list with zero phone numbers or colleague wages exposed; sign in with a newly created temporary password and confirm mandatory password change before accessing store pages; attempt invalid and deactivated logins and confirm clear Danish `401` messages.

### Implementation for User Story US-02

- [X] T028 [P] [US-02] Create auth Pydantic schemas (`LoginRequest`, `ChangePasswordRequest` enforcing `new_password` `minLength: 8`, non-whitespace, and distinct from `current_password` per `FR-002`, `CurrentUserResponse`) in `backend/src/bodyshift/presentation/schemas/auth.py`
- [X] T029 [US-02] Implement `AuthService` (`authenticate` verifying `Argon2id` hash via `pwdlib[argon2]` and `is_active=TRUE`, creating opaque 256-bit session token + SHA-256 `token_hash` in `sessions`, `validate_session`, `change_password` validating `>= 8` non-whitespace chars distinct from current/temporary password and clearing `must_change_password=FALSE`, `logout` deleting session) in `backend/src/bodyshift/business/services/auth_service.py` and connect `deps.py` to `AuthService`
- [X] T030 [US-02] Implement `/api/v1/auth/login` (`POST` setting `HttpOnly; SameSite=Lax` cookie), `/api/v1/auth/logout` (`POST` `204` clearing cookie), `/api/v1/auth/me` (`GET`), and `/api/v1/auth/change-password` (`POST`) in `backend/src/bodyshift/presentation/api/routes/auth.py` and register router in `backend/src/bodyshift/main.py`
- [X] T031 [US-02] Build mobile-first Danish login screen (`frontend/src/pages/LoginPage.tsx`) and forced first-login password-change screen (`frontend/src/pages/ChangePasswordPage.tsx`), enforcing route guards in `frontend/src/App.tsx` so `must_change_password=true` redirects exclusively to `/skift-adgangskode`

### Tests for User Story US-02

- [X] T032 [US-02] Expand `backend/tests/integration/test_auth_employees.py` with tests covering login/logout cookie flags (`HttpOnly`, `SameSite=Lax`), invalid credentials & deactivated login Danish `401` errors (including active-session `401` revocation after deactivation), `must_change_password` `403 PASSWORD_CHANGE_REQUIRED` gating until password updated, `422` rejection of whitespace-only or identical-to-temporary `new_password`, and zero phone/wage fields in colleague `/employees` response

**Checkpoint**: User Stories `US-01` and `US-02` (Epic `E1`) are complete and independently verified.

---

## Phase 5 [Wave 1A]: User Story US-03 — Indmelde utilgængelighed og ferieønsker inden deadline (Priority: P1)

**Goal**: Allow *Butikschef* to open planning periods with a wish deadline (notifying all active employees), allow *Butiksmedarbejder* to submit/edit/withdraw unavailability and vacation wishes before the deadline, lock employee self-service edits once the deadline passes with clear Danish guidance, and allow *Butikschef* to record agreed late changes on an employee's behalf.

**Independent Test**: Open a planning period with a future deadline as Anna, verify active employees receive a deadline notification, submit and edit CBS exam unavailability as Freja before deadline, confirm Anna sees it in the planning overview, then test against a past-deadline period and verify Freja receives `403` Danish lock guidance while Anna can still record a late change for Freja.

### Implementation for User Story US-03

- [X] T033 [P] [US-03] Implement `PlanningRepository` (`list_periods`, `get_period`, `create_period`, `update_period_status`, `list_unavailability`, `get_unavailability`, `create_unavailability`, `update_unavailability`, `delete_unavailability`) in `backend/src/bodyshift/data/repositories/planning_repo.py` enforcing `end_date >= start_date`, `status IN ('OPEN_FOR_WISHES', 'LOCKED', 'PUBLISHED')`, `record_type IN ('UTILGAENGELIGHED', 'FERIEOENSKE')`, `ends_at > starts_at`, and `status IN ('REGISTRERET', 'AFVENTER', 'GODKENDT', 'AFVIST')`
- [X] T034 [P] [US-03] Create Pydantic DTOs (`PlanningPeriodCreate`, `PlanningPeriodRead`, `UnavailabilityCreate`, `UnavailabilityUpdate`, `UnavailabilityRead`) in `backend/src/bodyshift/presentation/schemas/planning.py`
- [X] T035 [US-03] Implement `PlanningService` in `backend/src/bodyshift/business/services/planning_service.py` handling period creation + active-staff deadline notifications (`CRITICAL_SHIFT`), employee unavailability/vacation submission & edits/withdrawal before `wish_deadline_at`, server-side post-deadline `403` rejection for `BUTIKSMEDARBEJDER` whenever either the linked `planning_period_id` OR any overlapping `planning_period` has passed `wish_deadline_at` (preventing `planning_period_id=NULL` lock bypass) with Danish message instructing contact with *Butikschef*, and manager on-behalf entry (`recorded_by = manager_id`)
- [X] T036 [US-03] Implement `/api/v1/planning-periods` (`GET`, `POST`) in `backend/src/bodyshift/presentation/api/routes/planning_periods.py` and `/api/v1/unavailability` (`GET`, `POST`, plus `PATCH`/`DELETE /api/v1/unavailability/{record_id}` for pre-deadline self-service edits) in `backend/src/bodyshift/presentation/api/routes/unavailability.py`, registering both in `backend/src/bodyshift/main.py`
- [X] T037 [US-03] Build Danish mobile/desktop unavailability & planning-period view (open-period form for *Butikschef*, deadline banner, date/time interval wish submission & withdrawal before deadline, locked state Danish message after deadline, and manager on-behalf entry) in `frontend/src/pages/UtilgaengelighedPage.tsx` and wire route `/utilgaengelighed` in `frontend/src/App.tsx`

### Tests for User Story US-03

- [X] T038 [US-03] Add integration tests in `backend/tests/integration/test_planning_schedules.py` verifying planning-period creation notifications, pre-deadline submission/edit/withdrawal, post-deadline race/rejection (`403` Danish message) for employees, and manager post-deadline entry on an employee's behalf

**Checkpoint**: User Story `US-03` is independently functional and tested.

---

## Phase 6 [Wave 1A]: User Story US-04 — Udarbejde og redigere vagtplan i kladdetilstand (inkl. fjernstyring) (Priority: P1)

**Goal**: Enable *Butikschef* to create and edit draft schedules (`KLADDE`) across day, week, and month views from any location without sending employee notifications or exposing drafts to *Butiksmedarbejder*, while automatically flagging uncovered staffing intervals within configured store opening hours.

**Independent Test**: Create a `KLADDE` schedule as Anna, add/edit/delete colour-coded shifts (*Åbnevagt*, *Mellemvagt*, *Lukkevagt*, *Vareopfyldning*), confirm zero notifications are created and `freja@bodyshift.dk` receives `403` / sees zero draft schedules, and verify any gap within configured opening hours (e.g., Mon–Fri `10:00–19:00`) is highlighted in the schedule summary and UI.

### Implementation for User Story US-04

- [X] T039 [P] [US-04] Implement `ScheduleRepository` (`list_schedules`, `get_schedule`, `create_schedule`, `update_schedule_status`, `list_shifts_for_schedule`, `list_shifts_in_window`, `get_shift`, `create_shift`, `update_shift`, `delete_shift`, `create_tombstone`, `list_tombstones_for_employee`, `insert_compliance_override`, `list_overrides_for_schedule`, `create_change_confirmation`, `list_change_confirmations`, `get_change_confirmation`, `update_change_confirmation_status`, `cancel_pending_swaps_for_shift`) in `backend/src/bodyshift/data/repositories/schedule_repo.py` enforcing `schedules.status IN ('KLADDE', 'UDGIVET')`, `shifts.ends_at > shifts.starts_at`, `break_minutes >= 0 AND break_minutes < 240`, `open_status IN ('NONE', 'LEDIG_VAGT', 'LEDIG_GRUNDET_SYGDOM')`, `version >= 1`, immutable `compliance_overrides` (insert-only, no update/delete), and `shift_change_confirmations`
- [X] T040 [P] [US-04] Implement pure-Python Danish public-holiday calculator (Meeus/Jones/Butcher Gregorian Easter formula covering all 10 statutory Danish holidays excluding Store Bededag, plus *Grundlovsdag* 5 Jun and *Juleaftensdag* 24 Dec as closed holidays, and *Nytårsaftensdag* 31 Dec as a `10:00–14:00` reduced-hours day eligible for holiday supplement) in `backend/src/bodyshift/business/rules/danish_holidays.py` and store opening-hour coverage-gap evaluator (respecting `store_opening_hours`, `closed_on_public_holidays`, and `10:00–14:00` on 31 Dec in `Europe/Copenhagen`, emitting zero gaps on closed weekdays/closed holidays, and emitting all three distinct `CoverageGapRead.gap_type` categories: `ZERO_COVERAGE` *"Ikke dækket"*, `MISSING_KEYHOLDER` *"Mangler nøglebærer"*, and `SICK_UNCOVERED` *"Sygemeldt – ikke dækket"*) in `backend/src/bodyshift/business/rules/engine.py`
- [X] T041 [P] [US-04] Create Pydantic DTOs (`ScheduleCreate`, `ScheduleSummary`, `ScheduleDetail`, `CoverageGapRead`, `ShiftRead` with `pending_confirmation_id`, `ShiftUpsertRequest`, `ShiftChangeConfirmationRead`, `ShiftChangeConfirmationRespondRequest`) in `backend/src/bodyshift/presentation/schemas/schedules.py` matching `contracts/openapi.yaml`
- [X] T042 [US-04] Implement draft schedule & shift CRUD methods in `backend/src/bodyshift/business/services/schedule_service.py` ensuring `KLADDE` schedules are hidden (`403`) from `BUTIKSMEDARBEJDER`, draft edits emit zero employee notifications, `local_date` is derived in `Europe/Copenhagen`, and coverage gaps + employee unavailability overlays are returned in `get_schedule_detail`
- [X] T043 [US-04] Implement `/api/v1/schedules` (`GET`, `POST`), `/api/v1/schedules/{schedule_id}` (`GET`), `/api/v1/schedules/{schedule_id}/shifts` (`POST`), and `/api/v1/shifts/{shift_id}` (`PATCH`, `DELETE` returning Danish `409 Conflict` if linked `time_entries` or `sick_reports` trigger `ON DELETE RESTRICT`) in `backend/src/bodyshift/presentation/api/routes/schedules.py` and `backend/src/bodyshift/presentation/api/routes/shifts.py`, registering both in `backend/src/bodyshift/main.py`
- [X] T044 [US-04] Build manager draft planner page with day/week/month switcher, colour-coded + Danish-labelled shift cards (`ShiftCard.tsx`), employee unavailability indicators, visually differentiated staffing-gap highlights (pairing distinct colour + icon + Danish text for `ZERO_COVERAGE` *"Ikke dækket"*, `MISSING_KEYHOLDER` *"Mangler nøglebærer"*, and `SICK_UNCOVERED` *"Sygemeldt – ikke dækket"* across day, week, and month views per `FR-010`), shift create/edit/delete drawer, and configurable opening-hours editor (`IndstillingerPage.tsx`) in `frontend/src/pages/PlanlaeggerPage.tsx`, `frontend/src/components/ShiftCard.tsx`, and `frontend/src/pages/IndstillingerPage.tsx`, wiring `/planlaegger` and `/indstillinger` routes in `frontend/src/App.tsx`

### Tests for User Story US-04

- [X] T045 [P] [US-04] Add unit tests for Danish public-holiday calculation (multiple years, Easter-anchored holidays, Store Bededag excluded) and opening-hour coverage-gap detection in `backend/tests/unit/rules/test_danish_holidays.py`
- [X] T046 [US-04] Expand `backend/tests/integration/test_planning_schedules.py` verifying draft CRUD, zero notifications during `KLADDE` edits, `403`/invisibility of `KLADDE` schedules for employees, and accurate opening-hour gap reporting

**Checkpoint**: User Story `US-04` is independently functional and tested.

---

## Phase 7 [Wave 1A]: User Story US-05 — Automatisk realtidskontrol af arbejdstidsregler og kompetencer (med logget nød-override) (Priority: P1)

**Goal**: Implement the single authoritative Danish labour-law and store competency engine in `business/rules/`, blocking non-compliant shift saves and schedule publications with specific Danish warnings (`409 Conflict`), while permitting *Butikschef* emergency overrides only with a mandatory written justification (`>= 5` chars) recorded in the immutable `compliance_overrides` audit log.

**Independent Test**: Attempt to save shifts violating each of the 7 rules (`REST_11H`, `WEEKLY_DAY_OFF`, `MAX_48H_AVG`, `MANDATORY_BREAK_6H`, `SHIFT_CONFLICT`, `KEYHOLDER_COVERAGE`, `NYANSAT_SUPERVISION`), confirm immediate specific Danish `409 Conflict` warnings (`< 2s`), then submit a manager override with written justification and confirm the shift saves and an immutable row is written to `compliance_overrides`.

### Implementation for User Story US-05

- [X] T047 [P] [US-05] Implement the 5 statutory Danish labour-law rules in `backend/src/bodyshift/business/rules/labour_law.py` anchored to `ZoneInfo("Europe/Copenhagen")`: `REST_11H` (`>= 660` min between consecutive shifts across midnight), `WEEKLY_DAY_OFF` (max 6 consecutive local working dates in any 7-day window), `MAX_48H_AVG` (rolling 17-week / 119-day net-hours average `<= 48.0`, deducting unpaid breaks, deduplicating worked vs. scheduled hours by replacing a past shift's planned hours with its closed linked `time_entry` net hours while including unscheduled `time_entries` and unclocked/future shifts, always dividing by `17` for new hires with `< 17` weeks history, crediting `GODKENDT` `FERIEOENSKE` at prorated `contract_weekly_hours`, retaining `is_sick_reported` shifts' scheduled net hours, and evaluating local calendar days with actual elapsed hours across 23h/25h DST transitions per `FR-011.3`), `MANDATORY_BREAK_6H` (shifts with gross duration `>= 360` min require `break_minutes >= 30` as a single contiguous break), and `SHIFT_CONFLICT` (overlapping shifts for the same employee as strictly non-overridable `can_override=False`; `UTILGAENGELIGHED` with `status='REGISTRERET'`, `FERIEOENSKE` with `status='GODKENDT'`, and registered sick leave as `BLOCKING`/`can_override=True`; and `FERIEOENSKE` with `status='AFVENTER'` as non-blocking advisory `WARNING`)
- [X] T048 [P] [US-05] Implement the 2 store competency rules in `backend/src/bodyshift/business/rules/competencies.py`: `KEYHOLDER_COVERAGE` (`>= 1` assigned, non-sick `AABNE_LUKKEANSVARLIG` providing unbroken continuous coverage across `[open_time, open_time + 30m]` and `[close_time - 30m, close_time]` on open days—allowing separate keyholders for opening vs. closing and skipping closed weekdays/closed public holidays—plus requiring `AABNE_LUKKEANSVARLIG` on any `VAREOPFYLDNING` shift) and `NYANSAT_SUPERVISION` (every minute of a `NYANSAT`-only employee's shift must overlap `>= 1` assigned, non-sick shift of a colleague with `ERFAREN` or `AABNE_LUKKEANSVARLIG`)
- [X] T049 [US-05] Wire all 7 rules into unified `evaluate_shift_assignment` and `evaluate_schedule_compliance` entry points in `backend/src/bodyshift/business/rules/engine.py` producing structured Danish `ComplianceWarning` items (`rule_code`, `severity="BLOCKING" | "WARNING"`, `employee_id`, `local_date`, `message_da`, `can_override`), returning day-level `KEYHOLDER_COVERAGE` as non-blocking `WARNING` during incremental `KLADDE` shift creation (preventing a bootstrap save deadlock) and `BLOCKING` on `SCHEDULE_PUBLISH`, published-shift edits/deletions, and swaps/claims
- [X] T050 [US-05] Integrate `engine.py` into `ScheduleService` (`create_shift`, `update_shift`, `validate_schedule`) in `backend/src/bodyshift/business/services/schedule_service.py`: block `BLOCKING` violations by default with `ComplianceViolationError` (`409 Conflict`), attach non-blocking `KLADDE` `KEYHOLDER_COVERAGE` warnings to `ShiftRead.warnings`, validate `OverrideInput` (`override_confirmed=True` and `char_length(trim(justification)) >= 5`) for `BUTIKSCHEF` only, persist immutable `compliance_overrides` rows (`context_type='SHIFT_SAVE'`) inside the same `UnitOfWork` transaction, and when an override affects an assigned employee create a `shift_change_confirmations` (`EMERGENCY_OVERRIDE`, `AFVENTER_MEDARBEJDER`) + `CRITICAL_SHIFT` notification per `FR-012`
- [X] T051 [US-05] Add `POST /api/v1/schedules/{schedule_id}/validate` route in `backend/src/bodyshift/presentation/api/routes/schedules.py` and ensure `POST /schedules/{schedule_id}/shifts` and `PATCH /shifts/{shift_id}` return `409 ComplianceConflictError` on violations
- [X] T052 [US-05] Build reusable Danish `ComplianceWarningModal` component (displaying exact violated rules in Danish + optional *Butikschef* emergency override checkbox and mandatory written justification field) in `frontend/src/components/ComplianceWarningModal.tsx` and integrate real-time validation banners + override flow into `frontend/src/pages/PlanlaeggerPage.tsx`

### Tests for User Story US-05

- [X] T053 [P] [US-05] Create comprehensive boundary unit tests in `backend/tests/unit/rules/test_labour_law.py` (10h59m fail vs. 11h00m pass across midnight, 6 consecutive days pass vs. 7 fail, 48.00h vs. 48.01h rolling 17-week average with unpaid breaks excluded, closed `time_entries` deduplicated against linked `shifts`, new hires `< 17w` fixed `/17` divisor, prorated `GODKENDT` vacation credit, `is_sick_reported` scheduled-hours retention, and 23h/25h CET/CEST DST transitions, 5h59m/0m break pass vs. 6h00m/29m fail vs. 6h00m/30m pass, non-overridable double-booking & absence conflicts)
- [X] T054 [P] [US-05] Create competency & engine unit tests in `backend/tests/unit/rules/test_competencies.py` and `backend/tests/unit/rules/test_engine.py` (missing keyholder or partial gap in first/last 30m, separate opening/closing keyholders pass, closed public holiday skip pass, non-keyholder assigned to `VAREOPFYLDNING` fail, solo *Nyansat* partial uncovered tail fail vs. fully overlapped by *Erfaren*/*Åbne-/lukkeansvarlig* pass, multi-rule aggregation)
- [X] T055 [US-05] Add API integration tests in `backend/tests/integration/test_planning_schedules.py` verifying default `409 ComplianceConflictError` blocking, non-blocking `WARNING` on incremental `KLADDE` shift creation followed by hard `409` block on `publish` if keyholder coverage remains missing, rejection of short/blank override justifications, and immutable `compliance_overrides` logging when *Butikschef* overrides

**Checkpoint**: User Story `US-05` is complete; the authoritative Danish labour-law & competency engine is verified at every boundary.

---

## Phase 8 [Wave 1A]: User Story US-06 — Udgive vagtplan som én fælles sandhedskilde (SSOT) (Priority: P1)

**Goal**: Allow *Butikschef* to publish a validated (or explicitly overridden) draft schedule with one click, atomically switching it to `UDGIVET` (SSOT), notifying all affected employees in real time, and automatically notifying affected employees on any subsequent edit or deletion of a published shift.

**Independent Test**: Attempt to publish a draft containing an unresolved compliance violation and confirm `409 Conflict` blocks publication; resolve (or override with justification), click *Udgiv vagtplan*, confirm status becomes `UDGIVET`, employees immediately see the schedule and receive a Danish notification (`schedule.published` WS event), then edit a published shift and confirm the assigned employee receives an explicit change notification.

### Implementation for User Story US-06

- [X] T056 [US-06] Implement `publish_schedule` (running full `evaluate_schedule_compliance`, blocking with `409` unless clean or valid `OverrideInput` logged with `context_type='SCHEDULE_PUBLISH'`, setting `status='UDGIVET'`, `published_at=NOW()`, `published_by=manager_id`, updating linked `planning_period.status='PUBLISHED'`, dispatching Danish notifications + `schedule.published` WS event), post-publish shift edit/delete change notifications + `shift_assignment_tombstones` insertion + `version` increment + automatic cancellation (`ANNULLERET`) & notification of pending `swap_requests` when deleting or modifying `starts_at`/`ends_at`/`employee_id`/`shift_type_id`/`break_minutes` (`FR-013`), and `< 4 weeks` (`< 28 days`) published-shift time-edit `shift_change_confirmations` (`SHORT_NOTICE_EDIT`) plus `list_change_confirmations` & `respond_to_change_confirmation` (`ACCEPTER` confirming and notifying *Butikschef*; `AFVIS` unassigning an overridden shift or reverting a short-notice edit to prior times + `.ics` update/tombstone + urgent *Butikschef* notification per `FR-012`/`FR-013`) in `backend/src/bodyshift/business/services/schedule_service.py`
- [X] T057 [US-06] Implement `POST /api/v1/schedules/{schedule_id}/publish` in `backend/src/bodyshift/presentation/api/routes/schedules.py` accepting optional `OverrideInput` and returning `200 OK` or `409 ComplianceConflictError`, plus `GET /api/v1/shift-change-confirmations` and `POST /api/v1/shift-change-confirmations/{confirmation_id}/respond` in `backend/src/bodyshift/presentation/api/routes/shifts.py`
- [X] T058 [US-06] Add one-click *Udgiv vagtplan* button, pre-publish compliance check summary (opening `ComplianceWarningModal` on conflict), live *Udgivet* badge, and *"Afventer medarbejderens accept"* indicator in `frontend/src/pages/PlanlaeggerPage.tsx`

### Tests for User Story US-06

- [X] T059 [US-06] Add integration tests in `backend/tests/integration/test_planning_schedules.py` verifying publish blocking on unresolved rules, override-assisted publish audit logging, `UDGIVET` visibility to employees, automatic Danish notifications on initial publish and subsequent published-shift edits, `< 4 weeks` notice & override `shift_change_confirmations` (*Accepter* and *Afvis* revert/unassign outcomes), and automatic cancellation (`ANNULLERET`) of pending swaps when a published shift is deleted or edited

**Checkpoint**: User Story `US-06` is independently functional and tested.

---

## Phase 9 [Wave 1A]: User Story US-07 — Se "Min vagtplan", samlet teamoversigt og synkronisere med privat kalender (Priority: P1)

**Goal**: Deliver mobile-first *"Min vagtplan"* (with date, time, break, shift type, and overlapping co-workers) and real-time *"Teamoversigt"* (zero colleague phone numbers or wages), plus private, revocable RFC 5545 `.ics` subscription feeds (`UID`, `SEQUENCE`, `VTIMEZONE`, 30-day `STATUS:CANCELLED` tombstones) and `.ics` download for Apple/Google Calendar.

**Independent Test**: Sign in as Freja on mobile (`375×812`), open *"Min vagtplan"* and *"Teamoversigt"* verifying co-workers are listed while colleague wages/phone numbers are absent; fetch `/api/v1/calendar/token`, download `/api/v1/calendar/{token}.ics` confirming valid RFC 5545 `VEVENT`s, edit/reassign a published shift and confirm `SEQUENCE` increments and a `STATUS:CANCELLED` tombstone appears, then rotate the token and confirm the old URL returns `404`.

### Implementation for User Story US-07

- [X] T060 [P] [US-07] Implement RFC 5545 iCalendar builder in `backend/src/bodyshift/business/exporters/ics_builder.py` emitting `PRODID:-//BodyShift//The Body Shop//DA`, `X-WR-CALNAME:BodyShift Vagter`, `VTIMEZONE` (`Europe/Copenhagen` CET/CEST), stable `UID:shift-{shift.id}@bodyshift.local`, `SEQUENCE:{shift.version}`, `SUMMARY:{shift_type.name_da} – The Body Shop`, `DESCRIPTION` with break & co-worker first names (zero phones/wages), and 30-day `STATUS:CANCELLED` tombstone `VEVENT`s per `contracts/realtime-and-external-interfaces.md` Section 3
- [X] T061 [US-07] Add `get_my_shifts` (returning published shifts for caller with overlapping `co_workers` projected as `EmployeeColleagueSummary`), `get_or_init_calendar_token`, `rotate_calendar_token` (256-bit `secrets.token_urlsafe(32)`), and `render_ics_feed_by_token` (returning `404` for unknown/null/deactivated tokens) to `backend/src/bodyshift/business/services/schedule_service.py`
- [X] T062 [US-07] Implement `GET /api/v1/shifts/mine` in `backend/src/bodyshift/presentation/api/routes/shifts.py` and `GET /api/v1/calendar/token`, `POST /api/v1/calendar/token`, and unauthenticated `GET /api/v1/calendar/{calendar_token}.ics` (`Content-Type: text/calendar; charset=utf-8`, `Cache-Control: no-store, must-revalidate`) in `backend/src/bodyshift/presentation/api/routes/calendar.py`, registering router in `backend/src/bodyshift/main.py`
- [X] T063 [P] [US-07] Build mobile-first *"Min vagtplan"* page (upcoming shifts, break, colour-coded + Danish-labelled shift type badge, overlapping co-workers, pending *Afventer accept* shift-change confirmation banner with *Accepter* / *Afvis* actions + optional note per `FR-012`/`FR-013`, quick calendar-sync modal with copyable Apple/Google `.ics` link, download `.ics` button, and rotate-link button) in `frontend/src/pages/MinVagtplanPage.tsx`
- [X] T064 [P] [US-07] Build real-time *"Teamoversigt"* page (day/week/month store schedule showing all active published shifts and competencies without wages or phone numbers, auto-refreshing on `schedule.published`/`shift.updated` WebSocket events) in `frontend/src/pages/TeamoversigtPage.tsx` and wire routes in `frontend/src/App.tsx`

### Tests for User Story US-07

- [X] T065 [P] [US-07] Add unit tests for RFC 5545 `.ics` output (`VTIMEZONE`, stable `UID`, incrementing `SEQUENCE`, `STATUS:CANCELLED` 30-day tombstone retention, zero private phone/wage fields) in `backend/tests/unit/exporters/test_ics_builder.py`
- [X] T066 [US-07] Add integration tests in `backend/tests/integration/test_planning_schedules.py` verifying `/shifts/mine` co-workers, GDPR-safe `/schedules/{id}` team overview, `.ics` feed generation, token rotation (`404` on old token), and tombstone cancellation after shift removal

**Checkpoint**: **Wave 1A Milestone Complete** — Digital SSOT schedule fully replaces the backroom paper calendar!

---

## Phase 10 [Wave 1B]: User Story US-10 — Bytte vagter, opslå og overtage ledige vagter med smarte kollegaforslag og statussporing (Priority: P1)

**Goal**: Enable employees on mobile to initiate pre-validated 1-to-1 swaps, direct handovers, and *Ledige vagter* postings, suggest only free, competency-qualified, labour-law-compliant colleagues, allow eligible colleagues to claim open shifts, auto-expire unanswered requests (`LEAST(created_at + 24h, shift.starts_at - 2h)`), and track live status without altering the published schedule until manager approval.

**Independent Test**: As Freja on mobile, query eligible colleagues for a published shift and confirm unqualified (*Nyansat* on a keyholder shift) or rule-violating colleagues are excluded; create a 1-to-1 swap and a *Ledige vagter* posting, accept/claim as Jasmina, verify live status transitions (`AFVENTER_KOLLEGA` → `AFVENTER_CHEF`) while the published schedule stays unchanged, and verify automatic `UDLOEBET` expiry after timeout.

### Implementation for User Story US-10

- [X] T067 [P] [US-10] Implement `SwapRepository` (`create_swap_request`, `get_swap_request`, `list_for_employee`, `list_all_store`, `update_status`, `expire_overdue_requests`, `cancel_competing_requests_for_shift`, `cancel_pending_for_employee`) in `backend/src/bodyshift/data/repositories/swap_repo.py` enforcing `request_type IN ('DIRECT_SWAP_1_TO_1', 'DIRECT_HANDOVER', 'OPEN_SHIFT_CLAIM', 'SICK_SHIFT_CLAIM')` and `status IN ('AFVENTER_KOLLEGA', 'AFVENTER_CHEF', 'GODKENDT', 'AFVIST_KOLLEGA', 'AFVIST_CHEF', 'UDLOEBET', 'ANNULLERET')`
- [X] T068 [P] [US-10] Create Pydantic DTOs (`EligibleColleagueRead`, `OpenShiftRead`, `SwapRequestCreate`, `ColleagueResponseRequest`, `SwapDecisionRequest`, `SwapRequestRead`) in `backend/src/bodyshift/presentation/schemas/swaps.py` matching `contracts/openapi.yaml`
- [X] T069 [US-10] Implement pre-validated swap & open-shift workflow in `backend/src/bodyshift/business/services/swap_service.py`: `get_eligible_colleagues` (evaluating all 7 rules from `engine.py` for every active colleague, supporting optional `counter_shift_id` to validate both employees and both dates for `DIRECT_SWAP_1_TO_1`), `post_shift_open` (owner-only, marking `open_status='LEDIG_VAGT'`), `list_open_shifts_with_eligibility` (returning `is_eligible` + Danish reason per shift for caller), `create_swap_request` (blocking ineligible candidates with `409 Conflict`, setting `expires_at = LEAST(created_at + 24h, shift.starts_at - 2h)` for `AFVENTER_KOLLEGA` and `expires_at = shift.starts_at` for `AFVENTER_CHEF` open/sick claims), lazy `expire_overdue_requests` (expiring `AFVENTER_KOLLEGA` past `expires_at` and `AFVENTER_CHEF` past `shift.starts_at`), `respond_as_colleague` (transitioning to `AFVENTER_CHEF` with `expires_at` updated to `shift.starts_at` or `AFVIST_KOLLEGA`, pushing `swap.updated` WS event + notifications), and `cancel_swap_request` (requester-only transition to `ANNULLERET` before manager decision)
- [X] T070 [US-10] Implement `GET /api/v1/shifts/open`, `GET /api/v1/shifts/{shift_id}/eligible-colleagues` (with optional `counter_shift_id` query param), and `POST /api/v1/shifts/{shift_id}/post-open` in `backend/src/bodyshift/presentation/api/routes/shifts.py`, plus `GET /api/v1/swap-requests`, `POST /api/v1/swap-requests`, `POST /api/v1/swap-requests/{swap_id}/colleague-response`, and `POST /api/v1/swap-requests/{swap_id}/cancel` in `backend/src/bodyshift/presentation/api/routes/swaps.py`, registering router in `backend/src/bodyshift/main.py`
- [X] T071 [US-10] Build mobile-first Danish *Ledige vagter & Vagtbytte* page (tabs for *Ledige vagter* with disabled/explained ineligible cards, *Nyt bytte / Overdrag* with pre-filtered smart colleague suggestions, and live *Mine anmodninger* status tracker with accept/decline/cancel buttons) in `frontend/src/pages/LedigeVagterOgByttePage.tsx` and wire route `/vagtbytte` in `frontend/src/App.tsx`

### Tests for User Story US-10

- [X] T072 [US-10] Add integration tests in `backend/tests/integration/test_swaps_sick.py` verifying smart colleague filtering (11h rest, keyholder, solo *Nyansat*, and 1-to-1 `counter_shift_id` dual-employee validation), ineligible open-shift claim `409` rejection, colleague accept/decline and requester cancel transitions, distinct auto-expiry (`AFVENTER_KOLLEGA` at `min(24h, start-2h)` vs. `AFVENTER_CHEF` at `shift.starts_at`), and published schedule immutability prior to manager approval

**Checkpoint**: User Story `US-10` is independently functional and tested.

---

## Phase 11 [Wave 1B]: User Story US-11 — Godkende eller afvise forhåndsvaliderede vagtbytter med ét klik (Priority: P1)

**Goal**: Present colleague-agreed swap requests and open-shift claims to *Butikschef* with immediate real-time labour-law and competency verification, allowing 1-click *Godkend* (atomically reassigning shifts under `SELECT ... FOR UPDATE`, updating `.ics` tombstones/`SEQUENCE`, cancelling competing bids, and notifying staff, with optional logged emergency override) or *Afvis* (leaving schedule unchanged and notifying both employees).

**Independent Test**: Open an `AFVENTER_CHEF` swap request as Anna, verify live compliance badge is displayed, click *Godkend* and confirm the shift owner updates atomically, competing pending bids on the same shift transition to `ANNULLERET`, the former assignee's `.ics` feed emits `STATUS:CANCELLED`, and both employees receive notifications; repeat with *Afvis* and verify schedule stays unchanged.

### Implementation for User Story US-11

- [X] T073 [US-11] Implement `decide_swap` in `backend/src/bodyshift/business/services/swap_service.py`: lock affected `shifts` row(s) (`SELECT ... FOR UPDATE`), re-evaluate all 7 compliance rules via `engine.py`, block with `409 ComplianceConflictError` unless clean or valid *Butikschef* `OverrideInput` (logging `compliance_overrides` with `context_type='SWAP_APPROVAL'`), atomically swap/reassign `employee_id`, reset `open_status='NONE'` and `is_sick_reported=FALSE`, increment `version`, insert `shift_assignment_tombstones` for former assignee(s), cancel all competing pending requests for the same shift(s) (`ANNULLERET`), persist Danish notifications, and emit `swap.updated` + `shift.updated` WS events; on `AFVIS`, set `AFVIST_CHEF` without altering shifts and notify affected employees
- [X] T074 [US-11] Implement `POST /api/v1/swap-requests/{swap_id}/manager-decision` (`BUTIKSCHEF` only) in `backend/src/bodyshift/presentation/api/routes/swaps.py` and include live compliance-summary badges on manager `GET /api/v1/swap-requests` responses
- [X] T075 [US-11] Add manager *Godkendelse af vagtbytter* queue with live Danish compliance check badges, one-click *Godkend* / *Afvis* buttons, and `ComplianceWarningModal` emergency override fallback in `frontend/src/pages/LedigeVagterOgByttePage.tsx`

### Tests for User Story US-11

- [X] T076 [US-11] Expand `backend/tests/integration/test_swaps_sick.py` verifying 1-click approval atomicity (1-to-1 swap + open-shift claim), competing-request auto-cancellation (`ANNULLERET`), `.ics` tombstone & `SEQUENCE` updates, `AFVIS` leaving shifts intact, manager override audit logging, and `403` for non-manager decision attempts

**Checkpoint**: User Stories `US-10` and `US-11` are complete and independently verified.

---

## Phase 12 [Wave 1B]: User Story US-12 — Melde akut sygdom direkte i appen (Priority: P1)

**Goal**: Allow *Butiksmedarbejder* to submit an acute sick report on one or more upcoming/in-progress scheduled shifts (after a mandatory confirmation modal) entering *Afventer chefens godkendelse* (`AFVENTER_CHEF`) with an urgent alert to *Butikschef*, allow *Butikschef* to approve/reject (or register an approved sick report directly, with a 15-minute reversal grace window unless already claimed), and upon approval flag the shift as `is_sick_reported=TRUE`, re-evaluate staffing/competency rules, and keep health notes private per GDPR.

**Independent Test**: Select one or more upcoming published shifts as Freja, confirm the modal and submit an acute sick report with a short note; verify the report starts as `AFVENTER_CHEF` (shift not yet marked sick-reported), sends an immediate urgent `SWAP_AND_SICK` alert to Anna, and keeps `note` hidden from colleagues; approve as Anna and verify `is_sick_reported=true`, absence visibility, and 15-minute reversal grace window (blocked with `409` after 15 minutes).

### Implementation for User Story US-12

- [X] T077 [P] [US-12] Implement `SickReportRepository` (`create_sick_report`, `get_by_id`, `list_for_employee`, `list_all_store`, `update_review_status`, `mark_released`) in `backend/src/bodyshift/data/repositories/sick_report_repo.py`
- [X] T078 [P] [US-12] Create Pydantic DTOs (`SickReportCreate` with `shift_ids` array and optional `employee_id` for *Butikschef* direct registration, `SickReportReviewRequest`, `SickReportRead` including `status`, `reviewed_by`, `reviewed_at`) in `backend/src/bodyshift/presentation/schemas/sick_reports.py` (ensuring `note` is never projected to unrelated colleagues)
- [X] T079 [US-12] Implement `report_acute_sickness` (supporting one or multiple upcoming/in-progress shifts before `ends_at`, rejecting past shifts with `409`, creating `sick_reports` in `AFVENTER_CHEF` for employees with urgent `SWAP_AND_SICK` alert to `BUTIKSCHEF` — or directly as `GODKENDT` + `shifts.is_sick_reported=TRUE` when registered by `BUTIKSCHEF`) and `review_sick_report` (manager `GODKEND`/`AFVIS` decision with 15-minute reversal grace window unless already claimed/reassigned, returning `409` once expired; on `GODKEND`, setting `shifts.is_sick_reported=TRUE`, re-evaluating `FR-010`/`FR-011` gaps/keyholder/solo-*Nyansat* rules, and emitting `shift.updated` WS event; on `AFVIS` reversal within 15m, restoring `is_sick_reported=FALSE`) in `backend/src/bodyshift/business/services/sick_leave_service.py`
- [X] T080 [US-12] Implement `POST /api/v1/sick-reports`, `GET /api/v1/sick-reports` (scoped to own reports for employees / all for *Butikschef*), and `POST /api/v1/sick-reports/{sick_report_id}/review` (`BUTIKSCHEF` only, enforcing 15-minute grace window for reversals) in `backend/src/bodyshift/presentation/api/routes/sick_reports.py`, registering router in `backend/src/bodyshift/main.py`
- [X] T081 [US-12] Add mobile *Meld akut sygdom* flow (multi-shift selector for multi-day illness, optional note, and mandatory confirmation modal *"Er du sikker på, at du vil sygemelde dig denne vagt…?"*) in `frontend/src/pages/MinVagtplanPage.tsx`, manager approve/reject + direct-register + 15-min undo controls, and registered sickness display in `frontend/src/pages/UtilgaengelighedPage.tsx`

### Tests for User Story US-12

- [X] T082 [US-12] Add integration tests in `backend/tests/integration/test_swaps_sick.py` verifying multi-shift sick-report creation in `AFVENTER_CHEF`, past-shift `409` rejection, ownership check (`403` when reporting another employee's shift), urgent manager alert delivery, `/review` manager approval setting `is_sick_reported=true` & reversal within 15-minute grace window vs. `409` expiry after 15 minutes, direct *Butikschef* registration, and privacy of `sick_reports.note` from other employees

**Checkpoint**: User Story `US-12` is independently functional and tested.

---

## Phase 13 [Wave 1B]: User Story US-13 — Frigive akut sygemeldt vagt som "Ledig grundet Sygdom" med ét klik (Priority: P1)

**Goal**: Enable *Butikschef* to release a sick-reported shift into *Ledige vagter* labelled *"Ledig grundet Sygdom"* with a single click, sending an urgent notification exclusively to free, competency-qualified, labour-law-compliant colleagues so acute coverage gaps close quickly.

**Independent Test**: Open a sick-reported shift as Anna, click *Frigiv akut vagt*, confirm it immediately appears in *Ledige vagter* with `open_status="LEDIG_GRUNDET_SYGDOM"`, verify urgent notifications are sent ONLY to eligible colleagues (e.g., Jasmina) and NOT to ineligible colleagues (e.g., *Nyansat* Sofie on a keyholder shift), then claim as Jasmina and approve as Anna to verify team-wide schedule update.

### Implementation for User Story US-13

- [X] T083 [US-13] Implement `release_sick_shift` in `backend/src/bodyshift/business/services/sick_leave_service.py`: verify `sick_report.status == 'GODKENDT'` (returning `409 Conflict` if still `AFVENTER_CHEF` or `AFVIST`), mark `shifts.open_status='LEDIG_GRUNDET_SYGDOM'`, record `released_as_open_at=NOW()` and `released_by=manager_id` on `sick_reports`, call `swap_service.get_eligible_colleagues` (7-rule compliance + competency filter), dispatch urgent `SWAP_AND_SICK` notifications exclusively to eligible colleagues, and broadcast `shift.updated` over WebSocket
- [X] T084 [US-13] Implement `POST /api/v1/sick-reports/{sick_report_id}/release-shift` (`BUTIKSCHEF` only) in `backend/src/bodyshift/presentation/api/routes/sick_reports.py`
- [X] T085 [US-13] Add urgent manager *Akut sygdom* banner with 1-click *Frigiv akut vagt* button and red *"Ledig grundet Sygdom"* badge in *Ledige vagter* in `frontend/src/pages/LedigeVagterOgByttePage.tsx` and `frontend/src/pages/PlanlaeggerPage.tsx`

### Tests for User Story US-13

- [X] T086 [US-13] Expand `backend/tests/integration/test_swaps_sick.py` verifying 1-click `LEDIG_GRUNDET_SYGDOM` release, exclusive notification targeting to compliant/qualified colleagues only, ineligible claim rejection, and full claim → manager-approval → schedule-updated cycle

**Checkpoint**: Epic `E3` (`US-10`–`US-13`) is complete and independently verified.

---

## Phase 14 [Wave 1B]: User Story US-14 — Kontekstbaseret vagtchat direkte på den enkelte vagt (Priority: P1)

**Goal**: Provide a contextual chat thread bound to any specific shift displaying automatic shift date, time window, and shift type header, with real-time WebSocket message delivery and a direct *"Overtag"* button on open-shift threads that submits a pre-validated claim to *Butikschef* approval without changing the schedule prematurely.

**Independent Test**: Open a specific shift's chat thread from *"Min vagtplan"* or *Ledige vagter*, send a message and confirm live WebSocket delivery with shift date/time/type context header; on an open shift thread, click *"Overtag"* as an eligible colleague (Jasmina) and confirm a `SHIFT_TAKEOVER_REQUEST` event and `AFVENTER_CHEF` swap request are created while an ineligible colleague (Sofie) receives `409 Conflict`.

### Implementation for User Story US-14

- [X] T087 [P] [US-14] Implement `ChatRepository` (`get_or_create_shift_thread`, `get_store_group_thread`, `get_or_create_direct_thread` using canonical `direct_pair_key="<min_uuid>:<max_uuid>"`, `list_threads_for_employee`, `get_thread`, `is_thread_member`, `list_messages`, `create_message`, `mark_thread_read`) in `backend/src/bodyshift/data/repositories/chat_repo.py` enforcing `thread_type IN ('SHIFT', 'STORE_GROUP', 'DIRECT_1_TO_1')`, `char_length(trim(body)) BETWEEN 1 AND 2000`, and `message_kind IN ('TEXT', 'SHIFT_TAKEOVER_REQUEST', 'SYSTEM_EVENT')`
- [X] T088 [P] [US-14] Create Pydantic DTOs (`ChatThreadCreate`, `ChatThreadRead` with embedded shift date/time/type/open_status context header, `ChatMessageCreate`, `ChatMessageRead`) in `backend/src/bodyshift/presentation/schemas/chat.py`
- [X] T089 [US-14] Implement shift-thread operations and direct takeover in `backend/src/bodyshift/business/services/chat_service.py`: open/get contextual `SHIFT` thread (enforcing `FR-024` access control: all active staff when `open_status != 'NONE'`, or ONLY assigned employee, `BUTIKSCHEF`, and active swap/handover participants on assigned non-open shifts, returning `403` otherwise), send message (blocking new posts with `409` once `NOW() >= shift.ends_at` as a read-only archive) + broadcast `chat.message` over `ConnectionManager` strictly to authorised recipients per `realtime-and-external-interfaces.md`, and `takeover_from_shift_thread` (validating shift is open, delegating to `swap_service.create_swap_request` for full 7-rule compliance, posting a `SHIFT_TAKEOVER_REQUEST` message linked via `initiated_from_chat_message_id`, and broadcasting both `chat.message` and `swap.updated`)
- [X] T090 [US-14] Implement `/api/v1/chat/threads` (`GET`, `POST`), `/api/v1/chat/threads/{thread_id}/messages` (`GET`, `POST`), and `/api/v1/chat/threads/{thread_id}/takeover` (`POST`) in `backend/src/bodyshift/presentation/api/routes/chat.py`, registering router in `backend/src/bodyshift/main.py`
- [X] T091 [US-14] Build contextual shift chat drawer/view (pinned shift date, time, shift-type badge, open status, live WebSocket message feed, read-only archive indicator after shift end, and *"Overtag"* CTA button enabled for eligible colleagues and **disabled with the specific Danish rule/competency reason** for ineligible colleagues per `FR-024`) in `frontend/src/pages/VagtOgTeamChatPage.tsx` and link *Vagtchat* buttons from `frontend/src/components/ShiftCard.tsx` and `frontend/src/pages/LedigeVagterOgByttePage.tsx`

### Tests for User Story US-14

- [X] T092 [US-14] Add REST + WebSocket integration tests in `backend/tests/integration/test_chat_announcements_notifications.py` verifying shift thread context header, assigned-shift `403` access denial & WS isolation for uninvolved colleagues, post-`ends_at` `409` read-only archive lock, real-time `chat.message` WebSocket push, eligible *"Overtag"* creating `AFVENTER_CHEF` request without mutating shift owner yet, and ineligible *"Overtag"* returning `409 Conflict`

**Checkpoint**: User Story `US-14` is independently functional and tested.

---

## Phase 15 [Wave 1B]: User Story US-15 — Dedikeret opslagstavle til officielle driftsbeskeder med læsekvittering (Priority: P1)

**Goal**: Provide a dedicated *Opslagstavle* separate from daily chat where *Butikschef* publishes official operational announcements to all staff or a specific competency group (*Åbne-/lukkeansvarlig*, *Erfaren*, *Nyansat*), notifying targeted recipients and recording per-employee read receipts so *Butikschef* sees exactly who has read and who has not.

**Independent Test**: Publish one announcement to `ALL` and one targeted to `AABNE_LUKKEANSVARLIG` as Anna; verify only targeted staff see the restricted post and receive notifications, acknowledge/read as Jasmina, and verify Anna's read-receipt roster accurately lists Jasmina under *Læst* and unread targeted colleagues under *Mangler at læse*.

### Implementation for User Story US-15

- [X] T093 [P] [US-15] Implement `AnnouncementRepository` (`create_announcement`, `list_visible_for_employee`, `list_all_with_receipts`, `get_announcement`, `record_read_receipt` using idempotent `ON CONFLICT DO NOTHING`) in `backend/src/bodyshift/data/repositories/announcement_repo.py` enforcing `target_audience IN ('ALL', 'AABNE_LUKKEANSVARLIG', 'ERFAREN', 'NYANSAT')`
- [X] T094 [P] [US-15] Create Pydantic DTOs (`AnnouncementCreate`, `AnnouncementReadReceipt` containing `employee: EmployeeColleagueSummary` and `read_at`, and `AnnouncementRead` embedding `read_by: list[AnnouncementReadReceipt]` and `unread_by: list[EmployeeColleagueSummary]` matching `contracts/openapi.yaml`) in `backend/src/bodyshift/presentation/schemas/announcements.py`
- [X] T095 [US-15] Implement `AnnouncementService` in `backend/src/bodyshift/business/services/announcement_service.py` (manager-only publishing, resolving targeted active recipients at publication time by `target_audience`, dispatching `ANNOUNCEMENT` notifications + `announcement.published` WS event, idempotent read-receipt recording via *"Markér som læst"*, and manager read/unread roster calculation excluding deactivated and post-publication employees from `unread_by` while showing all recorded receipts in `read_by`)
- [X] T096 [US-15] Implement `/api/v1/announcements` (`GET`, `POST` `BUTIKSCHEF` only) and `/api/v1/announcements/{announcement_id}/read` (`POST`) in `backend/src/bodyshift/presentation/api/routes/announcements.py`, registering router in `backend/src/bodyshift/main.py`
- [X] T097 [US-15] Build Danish *Opslagstavle* page (separate top-level navigation item, audience selector for *Butikschef*, clean noise-free announcement cards with explicit *"Markér som læst"* button for read receipt, and expandable *Læst / Mangler at læse* manager roster) in `frontend/src/pages/OpslagstavlePage.tsx` and wire route `/opslagstavle` in `frontend/src/App.tsx`

### Tests for User Story US-15

- [X] T098 [US-15] Expand `backend/tests/integration/test_chat_announcements_notifications.py` verifying audience targeting (`ALL` vs. `AABNE_LUKKEANSVARLIG`), non-manager `403` publish denial, idempotent read receipts, and accurate manager read vs. unread rosters

**Checkpoint**: User Story `US-15` is independently functional and tested.

---

## Phase 16 [Wave 1B]: User Story US-16 — Direkte beskeder, gruppechat og brugerstyrede notifikationer for fritidsro (Priority: P1)

**Goal**: Deliver real-time 1-to-1 colleague/manager messaging and store group chat without exposing private phone numbers, paired with server-enforced user notification preferences (`mute_group_chat`, `quiet_on_days_off`, `receive_critical_shift_alerts`, `web_push_enabled`) and W3C Web Push (VAPID) OS notification pop-ups via the PWA Service Worker.

**Independent Test**: Send 1-to-1 and store group chat messages between Freja and Jasmina confirming live WebSocket delivery and zero private phone numbers; enable `mute_group_chat` and `quiet_on_days_off` on a day Freja has no scheduled shift and confirm group/direct Web Push alerts are suppressed while opted-in `CRITICAL_SHIFT` alerts still dispatch; register a Web Push subscription and verify VAPID delivery and `404`/`410` stale subscription cleanup.

### Implementation for User Story US-16

- [X] T099 [US-16] Extend `ChatService` in `backend/src/bodyshift/business/services/chat_service.py` with `STORE_GROUP` and `DIRECT_1_TO_1` thread access control (enforcing membership `403` so non-participants cannot read or post to others' 1-to-1 threads, complementing `SHIFT` thread participant scoping from `T089`), WebSocket routing strictly to authorised thread recipients, and chat notification triggers (`GROUP_CHAT` / `DIRECT_CHAT`)
- [X] T100 [US-16] Extend `NotificationService` in `backend/src/bodyshift/business/services/notification_service.py` with W3C Web Push (`pywebpush` using VAPID keys from env or `store_settings`), server-side quiet-mode evaluator (`web_push_enabled`, `mute_group_chat`, `quiet_on_days_off` checked against whether recipient has an active non-sick shift on today's `Europe/Copenhagen` date — suppressing `GROUP_CHAT`, `DIRECT_CHAT`, and `TIME_AND_PAYROLL` Web Push pop-ups while letting `CRITICAL_SHIFT`/`SWAP_AND_SICK`/`ANNOUNCEMENT` follow `receive_critical_shift_alerts`), and automatic removal of `404`/`410` expired push endpoints
- [X] T101 [P] [US-16] Create Pydantic DTOs (`NotificationRead`, `NotificationPreferencesRead`, `NotificationPreferencesUpdate`, `VapidPublicKeyResponse`, `PushSubscriptionCreate`) in `backend/src/bodyshift/presentation/schemas/notifications.py`
- [X] T102 [US-16] Implement `/api/v1/notifications` (`GET`), `/api/v1/notifications/{notification_id}/read` (`POST`), `/api/v1/notifications/preferences` (`GET`, `PUT`), `/api/v1/notifications/vapid-public-key` (`GET`), and `/api/v1/notifications/push-subscriptions` (`POST` `201`) in `backend/src/bodyshift/presentation/api/routes/notifications.py`, registering router in `backend/src/bodyshift/main.py`
- [X] T103 [US-16] Complete `frontend/src/pages/VagtOgTeamChatPage.tsx` with store group chat, 1-to-1 colleague picker (names & roles only, zero phone numbers), and live WebSocket threads, plus add Danish notification bell (`frontend/src/components/NotificationBell.tsx`) and user notification-preference toggles (*Slå gruppechat fra*, *Ro på fridage*, *Modtag kritiske vagtopdateringer*, *Aktivér enhedsnotifikationer* calling `PushManager.subscribe()`) in `frontend/src/pages/IndstillingerPage.tsx`

### Tests for User Story US-16

- [X] T104 [US-16] Expand `backend/tests/integration/test_chat_announcements_notifications.py` with tests for 1-to-1 thread privacy (`403` for third party), real-time group & 1-to-1 WebSocket delivery, server-side `mute_group_chat` & `quiet_on_days_off` Web Push suppression (with mocked `pywebpush`), `CRITICAL_SHIFT` delivery on days off, and `404`/`410` expired subscription cleanup

**Checkpoint**: **Wave 1B Milestone Complete** — Private WhatsApp group is 100 % retired!

---

## Phase 17 [Wave 1C]: User Story US-18 — Aktivt stemple ind/ud, indsende afvigelser og se personlig timeoversigt (Priority: P1)

**Goal**: Enable *Butiksmedarbejder* to actively clock in and clock out on mobile (preventing simultaneous double clock-in at the PostgreSQL index level), auto-approve normal clock-outs within ±5 minutes of planned shift start/end, route deviations (`> ±5` min, unscheduled shifts, or manual corrections) to *Afventer godkendelse* with employee comment, and view all personal hours and statuses per calendar-month pay period.

**Independent Test**: Clock in as Freja on mobile, verify a second simultaneous clock-in returns `409 Conflict`; clock out within ±5 minutes of planned shift and confirm auto-transition to `GODKENDT` (`AUTO_WITHIN_5M`); submit a `+30 min` overtime deviation with comment and confirm status becomes `AFVENTER_GODKENDELSE` and appears with full detail in Freja's mobile pay-period overview (while another employee cannot view Freja's entries).

### Implementation for User Story US-18

- [X] T105 [P] [US-18] Implement `TimeEntryRepository` (`get_open_entry_for_employee`, `get_by_id`, `list_by_period`, `create_clock_in`, `update_clock_out`, `submit_deviation`, `apply_manager_decision`, `insert_audit_log`, `list_audit_logs`, `list_blocking_entries_for_period`, `insert_payroll_export`) in `backend/src/bodyshift/data/repositories/time_entry_repo.py` enforcing `pay_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'`, `clock_out_at IS NULL OR clock_out_at > clock_in_at`, `break_minutes >= 0`, `status IN ('REGISTRERET', 'AFVENTER_GODKENDELSE', 'GODKENDT', 'AFVIST_RETUR')`, `approval_source IN ('AUTO_WITHIN_5M', 'MANAGER_APPROVED')`, `uq_time_entries_single_open_clockin`, and immutable `time_entry_audit_logs`
- [X] T106 [P] [US-18] Create Pydantic DTOs (`ClockInRequest`, `ClockOutRequest`, `DeviationSubmitRequest`, `TimeEntryApproveRequest`, `TimeEntryRead`, `TimeEntryDetailWithSupplements`, `TimeControlPeriodResponse`) in `backend/src/bodyshift/presentation/schemas/time_entries.py`
- [X] T107 [US-18] Implement employee time-tracking methods (`clock_in` translating `uq_time_entries_single_open_clockin` violation to `409 Conflict` with Danish prompt to close/correct open entry and copying linked `shift.break_minutes` by default, `clock_out` defaulting unscheduled shifts `>= 6h` to `30` min unpaid break and `< 6h` to `0` unless supplied, auto-resetting `break_minutes` to `0` when a `>= 6h` planned shift clocks `< 6h` unless supplied, validating `0 <= break_minutes < gross_minutes`, and checking ±5 min planned-shift tolerance for `GODKENDT`/`AUTO_WITHIN_5M` vs. `AFVENTER_GODKENDELSE`, `submit_deviation` for missed clock-out/overtime/early-leave including resubmission from `AFVIST_RETUR` and post-shift corrections on `AUTO_WITHIN_5M` entries when no `payroll_exports` row exists for `pay_period` while returning `409` on `MANAGER_APPROVED`/exported entries, `list_my_entries`, and immutable `time_entry_audit_logs` snapshots) in `backend/src/bodyshift/business/services/time_tracking_service.py`
- [X] T108 [US-18] Implement `GET /api/v1/time-entries?period=YYYY-MM` (role-scoped), `POST /api/v1/time-entries/clock-in`, `POST /api/v1/time-entries/{entry_id}/clock-out`, and `POST /api/v1/time-entries/{entry_id}/deviation` in `backend/src/bodyshift/presentation/api/routes/time_entries.py`, registering router in `backend/src/bodyshift/main.py`
- [X] T109 [US-18] Build mobile-first Danish *Stempel & Mine timer* page (prominent *Stempel ind* / *Stempel ud* action card with live elapsed timer, missed-clock-out / overtime deviation submission form with comment, and monthly pay-period selector listing all entries with Danish status badges *Registreret* / *Afventer godkendelse* / *Godkendt* / *Returneret* mapped from `AFVIST_RETUR`) in `frontend/src/pages/StempelOgTimerPage.tsx` and wire route `/timer` in `frontend/src/App.tsx`

### Tests for User Story US-18

- [X] T110 [US-18] Add integration tests in `backend/tests/integration/test_time_payroll.py` verifying active clock-in, simultaneous double clock-in `409` rejection, linked `shift.break_minutes` inheritance on auto-approved >=6h shifts (`AUTO_WITHIN_5M`), `>5` min deviation routing to `AFVENTER_GODKENDELSE`, post-shift correction allowed on `AUTO_WITHIN_5M` before payroll export and blocked (`409`) once `MANAGER_APPROVED` or exported, audit log creation, and `403` ownership isolation across employees

**Checkpoint**: User Story `US-18` is independently functional and tested.

---

## Phase 18 [Wave 1C]: User Story US-19 — Godkende faktiske timer/afvigelser og eksportere løngrundlag til salary.dk (Priority: P1)

**Goal**: Provide *Butikschef* a side-by-side pay-period time-control view (planned vs. clocked hours, employee deviation comments, and configurable `+29`/`+52`/`+58 kr./t` supplements), immutable approval/adjustment/return locking, and a hard-blocked `salary.dk` UTF-8 BOM semicolon CSV export completing in `< 3 seconds`.

**Independent Test**: Open a pay period in Anna's time-control view containing both auto-approved entries and a pending deviation; confirm `GET /api/v1/payroll/export?period=YYYY-MM` returns `409 Conflict` listing all open/unapproved entries; approve/adjust the pending entry and confirm immutable `time_entry_audit_logs` entry; re-run export and verify a UTF-8 BOM `;`-delimited CSV with Danish decimal commas, exact Danish headers, accurate supplement math, and `payroll_exports` audit row downloads in `< 3 seconds`.

### Implementation for User Story US-19

- [X] T111 [P] [US-19] Implement supplement slicer & `salary.dk` CSV exporter in `backend/src/bodyshift/business/exporters/salary_csv.py`: `Europe/Copenhagen` minute-level partitioning into `Normaltimer`, `Aftentimer` (Mon–Fri 18:00–24:00, `+29 kr./t`), `Lørdagstimer` (Sat 15:00–24:00, `+52 kr./t`), and `Søn- og helligdagstimer` (Sun & Danish public holidays via `danish_holidays.py`, `+58 kr./t` taking precedence) with normal-hours-first unpaid-break deduction (deducting `break_minutes` from `Normaltimer` first, then lowest-rate supplement minutes if `break_minutes` exceeds `Normaltimer`), including deactivated employees with `> 0` approved hours and excluding `0`-hour employees, `Decimal` `ROUND_HALF_UP` to 2 decimals, UTF-8 BOM (`0xEF 0xBB 0xBF`), `;` delimiter, `,` decimal comma, `CRLF`, and exact header row `MedarbejderID;Navn;E-mail;Lønperiode;Normaltimer;Aftentimer;Lørdagstimer;Søn- og helligdagstimer;Timeløn (DKK);Tillæg (DKK);Bruttoløn (DKK)`
- [X] T112 [US-19] Implement manager time-control period overview (joining planned shifts, clocked/requested times, comments, `salary_csv.py` supplement breakdowns, and flagging a warning when an entry has gross duration `>= 6h` with `break_minutes < 30`) and `approve_or_return_entry` (`GODKENDT` / `MANAGER_APPROVED` lock or `AFVIST_RETUR` return with employee notification and immutable `time_entry_audit_logs`) in `backend/src/bodyshift/business/services/time_tracking_service.py`
- [X] T113 [US-19] Implement `PayrollService` in `backend/src/bodyshift/business/services/payroll_service.py` checking `list_blocking_entries_for_period` (raising `409 Conflict` listing every open clock-in or `REGISTRERET`/`AFVENTER_GODKENDELSE`/`AFVIST_RETUR` entry), returning the existing frozen `payroll_exports.csv_content` snapshot if `pay_period` was already exported, or otherwise generating CSV bytes via `salary_csv.py` and persisting an immutable `payroll_exports` record (`pay_period UNIQUE`, `employee_count`, `total_gross_dkk`, `csv_content`, `csv_sha256`, `exported_by`)
- [X] T114 [US-19] Implement `POST /api/v1/time-entries/{entry_id}/approve` (`BUTIKSCHEF` only) in `backend/src/bodyshift/presentation/api/routes/time_entries.py` and `GET /api/v1/payroll/export?period=YYYY-MM` (`BUTIKSCHEF` only, `Content-Type: text/csv; charset=utf-8`, `Content-Disposition: attachment; filename="bodyshift-loengrundlag-{period}.csv"`) in `backend/src/bodyshift/presentation/api/routes/payroll.py`, registering router in `backend/src/bodyshift/main.py`
- [X] T115 [US-19] Build manager Danish *Lønkontrol & salary.dk Eksport* page (pay-period selector, side-by-side table of planned vs. clocked hours, employee comments, supplement breakdown, 1-click *Godkend* / *Justér & godkend* / *Returnér* controls, unresolved-entries blocker panel, and *Eksportér til salary.dk (CSV)* download button) in `frontend/src/pages/LoenkontrolOgEksportPage.tsx` and wire route `/loenkontrol` (visible only to `BUTIKSCHEF`) in `frontend/src/App.tsx`

### Tests for User Story US-19

- [X] T116 [P] [US-19] Create unit tests for supplement slicing and CSV formatting in `backend/tests/unit/exporters/test_salary_csv.py` (weekday evening crossing 18:00, Saturday crossing 15:00, Sunday & Danish public holiday precedence over evening/Saturday, normal-hours-first break deduction, `Decimal` rounding, UTF-8 BOM prefix, `;` delimiter, `,` decimal comma, exact Danish header string, `æ/ø/å` preservation)
- [X] T117 [US-19] Expand `backend/tests/integration/test_time_payroll.py` verifying hard-block `409` on open clock-ins and unapproved deviations, manager approve/adjust/return locking + immutable `time_entry_audit_logs`, `BUTIKSMEDARBEJDER` `403` denial on approve/export, `< 3s` CSV download, and `payroll_exports` audit persistence

**Checkpoint**: **Wave 1C Milestone Complete** — Run mandatory MVP release gates `T134` (OpenAPI 3.0.3 parity) and `T135` (`401`/`403`/GDPR/`503` security suite) here per `plan.md` Section 7 before proceeding to Wave 2 (`16 Must Have` stories `US-01`–`US-07`, `US-10`–`US-16`, `US-18`–`US-19` production-ready!).

---

## Phase 19 [Wave 2]: User Story US-08 — Genbruge vagtskabeloner og følge normtimer og lønbudget (Priority: P2)

**Goal**: Enable *Butikschef* to save and apply 1-, 2-, or 4-week reusable shift templates into draft schedules with immediate compliance and availability validation, and view live updates of each employee's planned vs. contracted weekly hours plus estimated store wage costs (including supplements) while editing a schedule.

**Independent Test**: Save an existing schedule week as a 2-week template, apply it to a new draft schedule period as Anna and verify shifts are created in `KLADDE` with immediate rule/availability validation results; add or edit a shift and confirm each employee's planned-vs-norm hours and total estimated gross wage cost (base + evening/weekend/holiday supplements) update immediately.

### Implementation for User Story US-08

- [X] T118 [P] [US-08] Implement `TemplateRepository` (`list_templates`, `get_template_with_items`, `create_template_with_items`, `delete_template`) in `backend/src/bodyshift/data/repositories/template_repo.py` enforcing `weeks_count IN (1, 2, 4)`, `week_offset BETWEEN 0 AND 3`, `weekday BETWEEN 0 AND 6`, and `end_time > start_time`
- [X] T119 [P] [US-08] Create Pydantic DTOs (`ShiftTemplateCreateFromSchedule`, `ShiftTemplateApplyRequest` with `mode: Literal["merge", "replace"] = "merge"`, `ShiftTemplateItemRead`, `ShiftTemplateRead`, `ShiftTemplateApplyResponse` with `deactivated_assignee_notices_da`, `EmployeeNormSummary`, `ScheduleBudgetSummary`) in `backend/src/bodyshift/presentation/schemas/templates.py` matching `contracts/openapi.yaml`
- [X] T120 [US-08] Implement `TemplateService` (`list_templates`, `save_template_from_schedule`, `delete_template`, `apply_template_to_draft` projecting template items onto target dates in `Europe/Copenhagen` into `KLADDE` only, supporting `mode='merge'` as default vs. `mode='replace'` for target date range, converting deactivated template assignees to `employee_id=NULL` unassigned shifts with Danish `deactivated_assignee_notices_da`, and returning immediate `evaluate_schedule_compliance` warnings + unavailability conflicts) in `backend/src/bodyshift/business/services/template_service.py`, and add real-time per-employee norm-hours & estimated store wage-cost calculator (reusing `salary_csv.py` supplement logic + `store_settings.weekly_wage_budget_dkk`) to `ScheduleService.get_schedule_detail` in `backend/src/bodyshift/business/services/schedule_service.py`
- [X] T121 [US-08] Implement `GET /api/v1/templates`, `POST /api/v1/templates`, `DELETE /api/v1/templates/{template_id}`, and `POST /api/v1/templates/{template_id}/apply` (`BUTIKSCHEF` only) in `backend/src/bodyshift/presentation/api/routes/templates.py`, registering router in `backend/src/bodyshift/main.py`
- [X] T122 [US-08] Add *Gem som skabelon* / *Anvend skabelon* (1/2/4-ugers rul with default *Flet* vs. confirmable *Erstat eksisterende kladdevagter* toggle and deactivated-assignee Danish notice banner) controls and live *Normtimer & Lønbudget* side panel (planned vs. contract hours per employee, estimated base + supplements vs. store budget) in `frontend/src/pages/PlanlaeggerPage.tsx`

### Tests for User Story US-08

- [X] T123 [US-08] Add integration tests in `backend/tests/integration/test_templates_absence.py` verifying 1/2/4-week template creation, application into a draft schedule with immediate compliance & availability checks, `403` denial for employees, and accurate real-time norm-hours + estimated wage-cost (with supplements) updates

**Checkpoint**: User Story `US-08` is independently functional and tested.

---

## Phase 20 [Wave 2]: User Story US-09 — Håndtere og godkende ferie- og fraværsønsker samlet (Priority: P2)

**Goal**: Provide *Butikschef* a consolidated team absence calendar showing overlapping vacation wishes, approved vacations, and sick leave across the entire team (highlighting keyholder overlaps), allowing approval or rejection with automatic employee notification and scheduling lock on approved vacation dates.

**Independent Test**: Submit overlapping vacation requests from two employees (including a keyholder), open Anna's consolidated absence calendar confirming overlap visibility across wishes, approved leave, and sickness; approve one and reject the other, confirm both employees receive Danish notifications, and verify attempting to schedule a shift on the approved vacation triggers a `SHIFT_CONFLICT` compliance block.

### Implementation for User Story US-09

- [X] T124 [US-09] Extend `PlanningService` in `backend/src/bodyshift/business/services/planning_service.py` with `get_team_absence_calendar` (combining `unavailability_records` and `sick_reports` with employee competency tags to highlight overlapping keyholder absences) and `review_vacation_wish` (`GODKENDT` / `AFVIST`, detecting overlapping draft/published shifts and requiring manager confirmation to unassign them—cancelling pending swaps, creating `.ics` tombstones, and notifying on published shifts—setting `reviewed_by` and `reviewed_at`, sending Danish notification to the employee, and enforcing booking lock via `SHIFT_CONFLICT` in `labour_law.py`)
- [X] T125 [US-09] Implement `GET /api/v1/unavailability/calendar` (`BUTIKSCHEF` only, wiring `get_team_absence_calendar`) and `POST /api/v1/unavailability/{record_id}/review` (`BUTIKSCHEF` only, returning `409 VacationConflictError` with `conflicting_shifts` unless `confirm_unassign_conflicting_shifts=true` per `FR-017`) in `backend/src/bodyshift/presentation/api/routes/unavailability.py`
- [X] T126 [US-09] Build consolidated Danish *Fraværskalender* view for *Butikschef* (timeline showing overlapping *Ferieønsker*, *Godkendt ferie*, *Utilgængelighed*, and *Sygdom*, keyholder overlap warning badge, *Godkend* / *Afvis* actions, and conflicting-shifts confirmation modal when approving a vacation overlapping existing shifts) in `frontend/src/pages/FravaerskalenderPage.tsx` and wire route `/fravaer` in `frontend/src/App.tsx`

### Tests for User Story US-09

- [X] T127 [US-09] Expand `backend/tests/integration/test_templates_absence.py` verifying consolidated team absence calendar visibility, vacation approval & rejection notifications, `403` for non-manager review, and automatic `SHIFT_CONFLICT` lock when scheduling on approved vacation dates

**Checkpoint**: **Wave 2 Complete (`US-08`, `US-09`)!**

---

## Phase 21 [Wave 3]: User Story US-17 — Digitale vagttjeklister og overleveringsnoter mellem vagter (Priority: P3)

**Goal**: Allow employees to view and check off shift-type opening/closing checklists (with live completion status visible to *Butikschef*) and write/read timestamped handover notes for the next shift crew.

**Independent Test**: Open an *Åbnevagt* or *Lukkevagt* as Freja, check off checklist items and confirm Anna sees updated completion progress; post a handover note (e.g., *"Mangler byttepenge i kasse 1"*) and confirm the next shift crew sees the note with author name and timestamp.

### Implementation for User Story US-17

- [X] T128 [P] [US-17] Implement `ChecklistRepository` (`list_templates_for_shift_type`, `replace_templates_for_shift_type`, `list_completions_for_shift`, `toggle_completion`, `list_handover_notes_for_date_or_shift`, `create_handover_note`) in `backend/src/bodyshift/data/repositories/checklist_repo.py` enforcing `handover_notes.note_body` `CHECK (char_length(trim(note_body)) BETWEEN 1 AND 1000)`
- [X] T129 [P] [US-17] Create Pydantic DTOs (`ChecklistTemplateItemInput`, `ChecklistTemplateItemRead`, `ChecklistTemplateReplaceRequest`, `ChecklistItemStatusRead`, `ChecklistToggleRequest`, `HandoverNoteCreate`, `HandoverNoteRead`) in `backend/src/bodyshift/presentation/schemas/checklists.py` matching `contracts/openapi.yaml`
- [X] T130 [US-17] Implement `ChecklistService` in `backend/src/bodyshift/business/services/checklist_service.py` (manager-only `list_checklist_templates` & `replace_checklist_templates` per `FR-028`, fetching shift-type checklist items + completion status for assigned staff & *Butikschef*, toggling item completions with `completed_by`/`completed_at` without blocking clock-out, and listing/adding timestamped handover notes visible to *Butikschef* and shifts on the same business day plus the next open business day skipping closed days/holidays)
- [X] T131 [US-17] Implement `GET /api/v1/shift-types/{shift_type_id}/checklist-templates`, `PUT /api/v1/shift-types/{shift_type_id}/checklist-templates` (`BUTIKSCHEF` only), `GET /api/v1/shifts/{shift_id}/checklist`, `POST /api/v1/shifts/{shift_id}/checklist`, `GET /api/v1/shifts/{shift_id}/handover-notes`, and `POST /api/v1/shifts/{shift_id}/handover-notes` in `backend/src/bodyshift/presentation/api/routes/shifts.py`
- [X] T132 [US-17] Add shift-detail Danish *Vagttjekliste* (interactive checkboxes + completion progress visible to *Butikschef*), *Overleveringsnoter* panel (author + timestamp) in `frontend/src/components/ShiftCard.tsx`, `frontend/src/pages/MinVagtplanPage.tsx`, and `frontend/src/pages/PlanlaeggerPage.tsx`, and *Butikschef* shift-type checklist-template editor in `frontend/src/pages/IndstillingerPage.tsx`

### Tests for User Story US-17

- [X] T133 [US-17] Add integration tests in `backend/tests/integration/test_checklists_handover.py` verifying *Butikschef* checklist-template creation/editing (`403` for *Butiksmedarbejder*), shift-type checklist retrieval, completion toggle visibility to *Butikschef*, and handover note creation/reading across consecutive shifts and next open business day (skipping closed days) with author and timestamp

**Checkpoint**: **Wave 3 Complete — All 19 Danish user stories (`US-01`–`US-19`) implemented and independently tested!**

---

## Phase 22: Polish, Cross-Cutting Verification & Exam Deliverables

**Purpose**: Final OpenAPI contract parity enforcement, complete `401`/`403`/GDPR security audit suite, DB outage resilience check, Danish UI & performance review, and exam deliverables (`D2`, `D3`, `D8`, `D9`).

- [X] T134 [P] Implement OpenAPI 3.0.3 contract parity test verifying every path, HTTP method, response status code, and schema in live `app.openapi()` matches `specs/001-bodyshift-mvp/contracts/openapi.yaml` (executed as a mandatory gate at Wave 1C MVP checkpoint and re-verified after Waves 2–3 so Swagger UI on `:8081` is 100 % synced) in `backend/tests/contract/test_openapi_sync.py`
- [X] T135 [P] Implement comprehensive Security & GDPR verification suite in `backend/tests/security/test_rbac_gdpr_revocation.py` (executed as a mandatory gate at Wave 1C MVP checkpoint and re-verified after Waves 2–3) testing the complete `401 Unauthorized` vs. `403 Forbidden` matrix across all *Butikschef* and *Butiksmedarbejder* endpoints, WebSocket `4401`/`4403` auth & query-token rejection, instant deactivation revocation across HTTP/WS/`.ics`, zero leakage of password hashes/private phone numbers/colleague wages/private time entries, and `503 Service Unavailable` clean Danish handling when DB is unreachable
- [X] T136 [P] Write complete production-ready `README.md` (`D2`) containing the system architecture Mermaid diagram, end-to-end request trace, one-command `docker compose up --build` setup & seeded demo credentials, smartphone HTTPS `cloudflared` Web Push demo instructions, PostgreSQL persistence + `pg_dump`/`pg_restore` backup/restore procedure, and secret-leak incident & rotation runbook
- [X] T137 [P] Write `CONTRIBUTE.md` (`D3`, exact filename) documenting the Spec Kit workflow, small-batch change-summary approval & verification rule, exact `pytest` & `docker compose` test commands, commit message conventions with task IDs, and Gemini 4 model-selection guide (`Carbon`, `Neon`, `Hydrogen`)
- [X] T138 Audit Danish UI copy, mobile (`375px` minimum width with zero horizontal scrolling, `>= 44×44 px` touch targets, 1–2 tap primary actions) & desktop responsive layout, WCAG 2.1 AA text contrast (`>= 4.5:1`), visible focus indicators, semantic Danish `aria-label`s, non-colour-only cues (icon + Danish text for shift types, 3 staffing-gap types, and compliance warnings), all 5 explicit Danish zero-state messages from `FR-006`, `< 2s` schedule/rule/chat latency (`SC-001`), `< 3s` CSV export latency (`SC-002`), and unsaved form-state preservation on `503` DB outage across `frontend/src/`
- [X] T139 Run end-to-end validation per `specs/001-bodyshift-mvp/quickstart.md` (fresh-clone `docker compose up --build`, full `docker compose exec backend pytest -v`, Swagger UI at `http://localhost:8081`, Scenarios A–D, `docker compose down && up` persistence check, `pg_dump`/`pg_restore`, and `docker compose stop db` outage check)
- [X] T140 Update `docs/prompt-log.md` (`D9`) with curated key prompts, model usage, and AI decision review outcomes, and generate the final `/speckit-converge` verification audit report in `docs/converge-report.md` (`D8`)

---

## Phase 23: Post-Verification User Findings & UX Refinements (`T141`–`T145`)

**Purpose**: Address all 5 concrete functional, compliance, and UX findings discovered during hands-on browser walkthrough (`context/team/mistakes/Noter til vores system der skal rettes op på.md`).

- [X] T141 [US-01] Add deactivated-employee lifecycle recovery (`POST /api/v1/employees/{employee_id}/reactivate` and `DELETE /api/v1/employees/{employee_id}` returning `EmployeeDeleteResponse`, permanently deleting unused mistake profiles or anonymising/releasing the email when historical records exist per `FR-003`), require at least one competency (`min_length=1`) on employee create/update (`FR-001`), and expose *Genaktivér* / *Slet / frigiv e-mail* actions in `backend/src/bodyshift/business/services/employee_service.py`, `backend/src/bodyshift/data/repositories/employee_repo.py`, `backend/src/bodyshift/presentation/api/routes/employees.py`, `backend/src/bodyshift/presentation/schemas/employees.py`, and `frontend/src/pages/MedarbejderePage.tsx` (removing `/employees/{employee_id}` DELETE and `/employees/{employee_id}/reactivate` from `DEFERRED_WAVE2_WAVE3_OPERATIONS` in `test_openapi_sync.py`)
- [X] T142 [US-03] [US-09] Update `PlanningService` (`backend/src/bodyshift/business/services/planning_service.py`) so employee-submitted `UTILGAENGELIGHED` starts as `AFVENTER` (alongside `FERIEOENSKE`), immediately notifies all active `BUTIKSCHEF` users linking to `/fravaer`, and allows `POST /api/v1/unavailability/{record_id}/review` + `frontend/src/pages/FravaerskalenderPage.tsx` to approve/reject **both** *Ferieønsker* and *Utilgængelighed* (`FR-008`, `FR-017`)
- [X] T143 [US-04] [US-05] Extend the rule engine (`backend/src/bodyshift/business/rules/competencies.py`, `labour_law.py`, `engine.py`, `backend/src/bodyshift/business/exceptions.py`, `backend/src/bodyshift/presentation/schemas/common.py`) with `MIN_STAFFING_2` (at least 2 assigned non-sick employees simultaneously on duty across open store hours, `FR-011.8`), `SHIFT_TYPE_HOURS` (*Åbnevagt* must cover opening within `+30m`; *Lukkevagt* must cover closing within `-30m`, `FR-011.9`), and specific violated Danish rule text directly in `ComplianceConflictError.detail` + `frontend/src/components/ComplianceWarningModal.tsx` / `frontend/src/pages/PlanlaeggerPage.tsx`
- [X] T144 [US-02] [US-16] Tailor `frontend/src/pages/IndstillingerPage.tsx` and global theme styling (`frontend/src/index.css`) so *Butiksmedarbejder* users only see personal settings (notifications, fritidsro, Web Push, and a persisted **Lyst / Mørkt farvetema** toggle) while *Butikkens åbningstider og vagttyper* is visible strictly to `BUTIKSCHEF` (`FR-006`)
- [X] T145 [US-16] Add unread chat message indicators (bold label + red unread-count pill badge on *Vagt- og teamchat* in `frontend/src/components/AppShell.tsx`), automatically mark `DIRECT_CHAT` / `GROUP_CHAT` notifications as read when opening `/chat` or reading threads (`backend/src/bodyshift/business/services/chat_service.py`, `frontend/src/pages/VagtOgTeamChatPage.tsx`, `frontend/src/context/NotificationContext.tsx`) so the notification bell counter updates immediately, and add/update backend & frontend tests covering `T141`–`T145`

---

## Phase 24: Deterministic Auto-Scheduler (`FR-033`, `T146`–`T148`)

**Purpose**: Provide *Butikschef* with a one-click **"Auto-udfyld kladde"** solver in *Vagtplanlægger* that builds/fills compliant draft shifts across open store days while respecting Danish holidays, min. 2 simultaneous staff, opening/closing keyholders, *Nyansat* supervision, approved absences, contract weekly hours, and all statutory labour-law rules.

- [X] T146 Implement deterministic draft auto-scheduler (`backend/src/bodyshift/business/services/auto_schedule_service.py`) generating/filling shifts on `KLADDE` schedules (open store hours via `danish_holidays.get_effective_store_hours`, min. 2 staff simultaneously, opening/closing *Åbne-/lukkeansvarlig* coverage, *Nyansat* + *Erfaren* overlap, `>= 30 min` breaks on `>= 6h` shifts, zero overlap with `GODKENDT`/`AFVENTER` unavailability or sickness, fair distribution toward `contract_weekly_hours` with full-time 37h staff prioritised on weekdays and approx. every 3rd weekend, and full verification through `evaluate_schedule_compliance`)
- [X] T147 Expose `POST /api/v1/schedules/{schedule_id}/auto-fill` (`BUTIKSCHEF` only, `ScheduleAutoFillRequest` & `ScheduleAutoFillResponse`) in `backend/src/bodyshift/presentation/api/routes/schedules.py`, `backend/src/bodyshift/presentation/schemas/schedules.py`, `backend/src/bodyshift/presentation/deps.py`, `backend/src/bodyshift/main.py`, and remove `("/schedules/{schedule_id}/auto-fill", "post")` from `DEFERRED_WAVE2_WAVE3_OPERATIONS` in `backend/tests/contract/test_openapi_sync.py`
- [X] T148 Wire **"Auto-udfyld kladde"** button and Danish summary/unresolved-issues report modal in `frontend/src/pages/PlanlaeggerPage.tsx`, `frontend/src/api/types.ts`, and `frontend/src/api/client.ts`, plus integration tests in `backend/tests/integration/test_auto_schedule.py` verifying valid draft generation, holiday skipping, keyholder/min-2 staffing, absence avoidance, and `403`/`409` guards

---

## Phase 25: Post-Patch Bugfixes & UX Polish (`T149`–`T153`)

**Purpose**: Resolve all 2nd-round findings and screenshots from `context/team/mistakes/Noter til vores system der skal rettes op på.md` (`Batch 14`, `Batch 16`, `Batch 17`, and post-Batch 27 visual/chat/rule regressions).

- [X] T149 [US-16] Fix **Chat flicker/skeleton loop**, **unwanted whole-page bottom auto-scroll**, and **missing last-message preview** in `frontend/src/pages/VagtOgTeamChatPage.tsx` (and `backend/src/bodyshift/business/services/chat_service.py` / `chat_repo.py` if needed for `last_message` snippet) so switching threads in both light and dark mode renders smoothly without flickering, scrolls only inside the message pane, and displays the latest message snippet (e.g. *"Anna: …"*) in the thread list
- [X] T150 [US-02] [US-16] Fix **Dark Mode contrast & translucent-surface regressions** in `frontend/src/index.css` (plus affected components like `NotificationBell.tsx`, `MinVagtplanPage.tsx`, `ShiftCard.tsx`, `VagtOgTeamChatPage.tsx`, `IndstillingerPage.tsx`) so translucent Tailwind classes (`bg-white/*`, `bg-stone-50/*`, `bg-brand-50/*`, `bg-emerald-50/*`, `bg-amber-50/*`, `bg-sky-50/*`, `bg-red-50/*`, `bg-purple-*`) and action buttons (*Tjekliste & noter*, *Vagtchat*, *Meld syg*, *Notifikationsklokke* header/items) all have crisp dark surfaces and `>= 4.5:1` WCAG AA text contrast
- [X] T151 [US-10] [US-11] [US-13] Fix **Swaps & Open Shifts UX/eligibility** in `frontend/src/pages/VagtbyttePage.tsx` and `backend/src/bodyshift/business/services/swap_service.py`: (a) pre-validate/disable claiming an open shift for ineligible colleagues (e.g. `NYANSAT` *Sofie*) with the exact Danish rule/competency reason instead of letting them bid; (b) notify eligible colleagues when an employee posts an open shift (`LEDIG_VAGT`, `FR-018`); (c) make rejected swap requests (`AFVIST_CHEF` / `AFVIST_KOLLEGA`) visually unmistakable with clear Danish status + manager note; and (d) clarify non-overridable double-booking vs. overridable manager approval in `VagtbyttePage.tsx`
- [X] T152 [US-03] [US-04] [US-05] Tighten **`SHIFT_TYPE_HOURS`** in `backend/src/bodyshift/business/rules/competencies.py` so *Åbnevagt* must start at or before store opening (`<= opens_at`, e.g. `10:00` on normal days, with `09:45` recommended default in `PlanlaeggerPage.tsx`) and *Lukkevagt* must end at or after store closing (`>= closes_at`); and in `frontend/src/pages/UtilgaengelighedPage.tsx` show a **"Gå til godkendelse"** button linking to `/fravaer` (instead of *Redigér* / *Træk tilbage*) when a *Butikschef* views employee-submitted pending registrations
- [X] T153 [US-05] [US-10] [US-16] Update and add backend & frontend tests in `backend/tests/integration/test_batch27_post_verification.py`, `backend/tests/unit/rules/test_competencies.py`, and `frontend/tests/` covering `T149`–`T152`, rebuild containers, and verify `ruff`, `pytest`, `npm test`, and `tsc --noEmit && vite build` all pass

---

## Phase 26: Runde 3 Fejlrettelser, Handlings-badges, Chat-læsekvitteringer & Holdopsætning (`T154`–`T159`)

**Purpose**: Resolve all remaining and newly added items in `context/team/mistakes/noter_til_vores_system_der_skal_rettes_op_på.md` (lines 16–36 & 53–73 + screenshots) prior to implementing Auto-Scheduler (`Batch 30 / T146–T148`).

- [X] T154 [US-04] [US-05] [US-10] [US-11] Fix swap keyholder evaluation when 2+ keyholders cover opening/closing (`backend/src/bodyshift/business/services/swap_service.py`: rely on `evaluate_shift_assignment` day-level `KEYHOLDER_COVERAGE` rather than a blanket keyholder ban when another keyholder remains on opening/closing), make weekend `LUKKEVAGT`/`AABNEVAGT` default times adapt to the selected day's configured store opening hours in `frontend/src/pages/PlanlaeggerPage.tsx`, remove the *"Normtimer & estimeret lønbudget"* panel from `PlanlaeggerPage.tsx` so it lives exclusively in `LoenkontrolPage.tsx`, and make rejected swaps (`AFVIST_CHEF`/`AFVIST_KOLLEGA`) + non-overridable double-booking reasons unmistakably clear in `frontend/src/pages/LedigeVagterOgByttePage.tsx`
- [X] T155 [US-16] Add per-message chat read/delivery receipts (*Leveret* / *Læst*) using `chat_thread_members.last_read_at` and real-time `chat.read` WebSocket broadcast across `backend/src/bodyshift/data/repositories/chat_repo.py`, `backend/src/bodyshift/business/services/chat_service.py`, `backend/src/bodyshift/business/models.py`, `backend/src/bodyshift/presentation/schemas/chat.py`, `specs/001-bodyshift-mvp/contracts/openapi.yaml`, `frontend/src/api/types.ts`, and `frontend/src/pages/VagtOgTeamChatPage.tsx`
- [X] T156 [US-09] [US-10] [US-15] [US-16] [US-18] [US-19] Add red circular pending-action count badges across navigation tabs in `frontend/src/context/NotificationContext.tsx` and `frontend/src/components/AppShell.tsx` (matching *Vagt- og teamchat* style): unread announcements on *Opslagstavle*, awaiting-reply swaps + eligible open shifts (staff) / `AFVENTER_CHEF` swaps (manager) on *Ledige vagter & bytte*, pending absences + sick reports (manager) on *Fraværskalender*, pending shift-change confirmations (staff) on *Min vagtplan*, and pending time deviations (manager) on *Lønkontrol & eksport*, synced live via WebSocket events
- [X] T157 [US-09] Fix *Fraværskalender* pending visual distinction & dark-mode badge contrast (`frontend/src/pages/FravaerskalenderPage.tsx` and `frontend/src/index.css`) so pending vacation (`F?`) and pending unavailability (`U?`) use distinct colours/legend labels (*Afventer ferie* vs *Afventer utilg.*) with crisp high-contrast dark text that never washes out in dark mode
- [X] T158 [US-01] [US-16] [US-18] Permanently lock `"Modtag kritiske vagtopdateringer"` ON (`frontend/src/pages/IndstillingerPage.tsx` & `backend/src/bodyshift/business/services/notification_service.py`), automatically bind employee clock-in to today's scheduled shift without a manual picker (`frontend/src/pages/StempelOgTimerPage.tsx` & `backend/src/bodyshift/business/services/time_tracking_service.py` blocking regular staff clock-in with `409 NO_SHIFT_TODAY` when unscheduled while keeping *Butikschef* manual/emergency registration in *Lønkontrol*), and update `backend/src/bodyshift/data/seed.py` to seed **1 Butikschef (37t) + 8 Butiksmedarbejdere (2×37t, 2×20t, 3×15t, 1×12t)** with realistic competencies
- [X] T159 [US-05] [US-10] [US-16] [US-18] Add/update backend & frontend tests covering `T154`–`T158` (`test_openapi_sync.py`, `backend/tests/integration/`, `frontend/tests/`), rebuild containers, and verify `ruff`, `pytest`, `npm test`, and `tsc --noEmit && vite build` all pass

---

## Phase 27: Runde 4 Fejlrettelser, Arbejdsgange, Notifikationsklokke & Fuld December-seed (`T160`–`T166`)

**Purpose**: Resolve all 6 newly reported findings in `context/team/mistakes/noter_til_vores_system_der_skal_rettes_op_på.md` (lines 75–85) across absence workflow/badges, payroll page layout, automatic sick-shift release & alert severity, notification "Mark all read", and full-month December demo seeding.

- [X] T160 [US-03] [US-09] Separate *Fraværskalender* vs. *Utilgængelighed* manager approvals & move the pending-action badge (`frontend/src/pages/FravaerskalenderPage.tsx`, `frontend/src/pages/UtilgaengelighedPage.tsx`, `frontend/src/context/NotificationContext.tsx`, `frontend/src/components/AppShell.tsx`, `backend/src/bodyshift/business/services/planning_service.py`): make *Fraværskalender* strictly a read-only calendar overview with zero approve/reject buttons or modals; move *Butikschef* `reviewVacationWish` (*Godkend* / *Afvis* buttons, rejection-note modal, and `409 VACATION_SHIFT_CONFLICT` conflicting-shifts confirmation modal) for pending *Ferieønsker* and *Utilgængelighed* directly into `UtilgaengelighedPage.tsx` (replacing the *"Gå til godkendelse"* redirect button); point manager absence notifications to `/utilgaengelighed`; and move the red circular pending-action count badge (`pendingAbsencesAndSick`) from `/fravaer` to `/utilgaengelighed`
- [X] T161 [US-08] [US-19] Reorder sections in `frontend/src/pages/LoenkontrolOgEksportPage.tsx` so time-entry registrations requiring approval, the time-control comparison table, and `salary.dk` CSV export appear first at the top, and *"Normtimer & estimeret lønbudget"* (`ScheduleBudgetPanel`) is placed at the bottom of the page
- [X] T162 [US-12] [US-13] Auto-release approved sick shifts immediately in `backend/src/bodyshift/business/services/sick_leave_service.py` (and `frontend/src/pages/UtilgaengelighedPage.tsx`, `frontend/src/pages/LedigeVagterOgByttePage.tsx`, `frontend/src/api/types.ts`): when *Butikschef* approves an employee sick report (`review_sick_report(..., decision="GODKEND")`) or directly registers a sick report (`report_acute_sickness` as `BUTIKSCHEF`), automatically set `shifts.open_status='LEDIG_GRUNDET_SYGDOM'`, `released_as_open_at=now_utc`, `released_by=actor.id`, evaluate `swap_service.get_eligible_colleagues`, dispatch urgent `SWAP_AND_SICK` notifications only to eligible colleagues, and surface `eligible_colleagues_notified` on the response so the shift is released immediately without a separate trip to *Ledige vagter & bytte* (keeping `POST /api/v1/sick-reports/{sick_report_id}/release-shift` idempotent if already released)
- [X] T163 [US-13] Fix toast/pop-up colour when no eligible colleagues can cover a released sick shift in `frontend/src/pages/UtilgaengelighedPage.tsx` and `frontend/src/pages/LedigeVagterOgByttePage.tsx`: when `eligible_colleagues_notified === 0` (*"Vagten er nu synlig som 'Ledig grundet Sygdom'. Ingen ledige kolleger opfylder alle vagtens kompetence- og arbejdstidsregler i øjeblikket."*), show a red error/alert toast (`variant: "error"`) instead of a green `"success"` toast, reserving `"success"` for when `eligible_colleagues_notified > 0`
- [X] T164 [US-16] Add **"Markér alt som læst"** to the notification centre: implement `mark_all_read` in `backend/src/bodyshift/data/repositories/notification_repo.py` and `NotificationService.mark_all_read` in `backend/src/bodyshift/business/services/notification_service.py`, expose `POST /api/v1/notifications/read-all` in `backend/src/bodyshift/presentation/api/routes/notifications.py` (+ schema in `schemas/notifications.py` and contract entry in `specs/001-bodyshift-mvp/contracts/openapi.yaml`), wire `markAllNotificationsRead` in `frontend/src/api/client.ts` and `frontend/src/context/NotificationContext.tsx`, and add a *"Markér alt som læst"* button in `frontend/src/components/NotificationBell.tsx`
- [X] T165 [US-04] [US-06] Fill the entire current/December published schedule in `backend/src/bodyshift/data/seed.py`: remove the 6-day representative limit (`len(selected_days) < 5`) and seed rule-compliant `UDGIVET` shifts across **all open non-holiday days of the current month** for the 8 store employees (`2×37t`, `2×20t`, `3×15t`, `1×12t`) respecting Danish holidays (`Juleaftensdag`, `1. Juledag`, `2. Juledag`, `Nytårsaftensdag 10:00–14:00`), min. 2 staff simultaneously, opening/closing keyholders, *Nyansat* supervision, 11h rest, weekly day off, and full-time weekend cadence, while preserving the sample pending swap and time entries
- [X] T166 [US-03] [US-09] [US-12] [US-13] [US-16] Add/update backend & frontend tests covering `T160`–`T165` (`test_openapi_sync.py`, `backend/tests/integration/test_swaps_sick.py`, `backend/tests/integration/test_chat_announcements_notifications.py`, `backend/tests/unit/test_batch3_foundation.py`, `backend/tests/integration/test_batch27_post_verification.py`, and `frontend/tests/`), rebuild containers, and verify `ruff`, `pytest`, `npm test`, and `tsc --noEmit && vite build` all pass

---

## Phase 28: Runde 5 Fejlrettelser — Ekskludér Chef fra Lønkontrol/Planlægning & Fuld December CSV-eksempel (`T167`–`T169`)

**Purpose**: Resolve the 2 final findings in `context/team/mistakes/noter_til_vores_system_der_skal_rettes_op_på.md` (lines 87–89): exclude `BUTIKSCHEF` from payroll control & default floor-worker scheduling, and ensure the prototype December `salary.dk` CSV export showcases all 8 `BUTIKSMEDARBEJDER` employees with December shifts.

- [X] T167 [US-01] [US-04] [US-08] [US-19] Exclude `BUTIKSCHEF` from payroll control, norm/budget summaries, and default floor-worker scheduling (`backend/src/bodyshift/business/services/schedule_service.py`, `backend/src/bodyshift/business/services/auto_schedule_service.py`, `backend/src/bodyshift/business/services/time_tracking_service.py`, `frontend/src/pages/PlanlaeggerPage.tsx`, `frontend/src/pages/LoenkontrolOgEksportPage.tsx`): filter `employee_norms` / `ScheduleBudgetPanel` and *Lønkontrol* employee selectors to `BUTIKSMEDARBEJDER` only, exclude `BUTIKSCHEF` from `auto_schedule_service.py` candidate shifts, and exclude `BUTIKSCHEF` from the default floor-worker shift-assignment list in `PlanlaeggerPage.tsx`
- [X] T168 [US-19] Enrich prototype December `salary.dk` CSV export in `backend/src/bodyshift/data/seed.py` (and/or add a non-rule-breaking prototype schedule-preview export helper in `LoenkontrolOgEksportPage.tsx` / `payroll_service.py` without relaxing `FR-032`'s `409` hard-block on unapproved `time_entries`) so exporting December produces a realistic `salary.dk` CSV example containing **all 8 `BUTIKSMEDARBEJDER` employees** with December shifts (while keeping Freja's sample pending deviation testable in *Lønkontrol*)
- [X] T169 [US-04] [US-08] [US-19] Add/update backend & frontend tests covering `T167`–`T168` (`backend/tests/integration/test_auto_schedule.py`, `backend/tests/integration/test_time_payroll.py`, `backend/tests/integration/test_batch27_post_verification.py`, and `frontend/tests/`), rebuild containers, and verify `ruff`, `pytest`, `npm test`, and `tsc --noEmit && vite build` all pass

---

## Phase 29: Runde 6 Fejlrettelser — Mobil Web Push & Samme-dags 11-timers Hvile (`T170`–`T172`)

**Purpose**: Resolve the 2 final findings in `context/team/mistakes/noter_til_vores_system_der_skal_rettes_op_på.md` (lines 91–93): fix end-to-end W3C Web Push delivery on smartphones, and allow non-overlapping same-day consecutive shifts (e.g. `10:00–14:30` + `14:30–19:00`) without triggering a false `0,0`h `REST_11H` block.

- [X] T170 [US-16] Diagnose and fix mobile PWA W3C Web Push delivery end-to-end (`backend/src/bodyshift/business/services/notification_service.py`, `backend/src/bodyshift/business/services/store_settings_service.py`, `backend/src/bodyshift/presentation/deps.py`, `backend/src/bodyshift/presentation/api/routes/notifications.py`, `specs/001-bodyshift-mvp/contracts/openapi.yaml`, `frontend/src/pages/IndstillingerPage.tsx`, `frontend/public/sw.js`): ensure `VAPID_SUBJECT` is a valid `mailto:` URI (required by Apple/Google push services), auto-unsubscribe & re-subscribe in `IndstillingerPage.tsx` when an existing `PushManager` subscription uses an outdated `applicationServerKey` (e.g. after DB reset), verify `vapid_credentials_provider` is wired on all notification dispatch paths, surface explicit Danish push error feedback, and add a *"Send test-notifikation"* button (`POST /api/v1/notifications/test-push`) so users can verify push delivery on their phone immediately
- [X] T171 [US-05] [US-10] Update `REST_11H` in `backend/src/bodyshift/business/rules/labour_law.py` (`check_rest_11h_for_shift`, `check_rest_11h_for_schedule`) so non-overlapping shifts on the **same local workday** (such as `10:00–14:30` followed immediately by `14:30–19:00`, or same-day split shifts) are treated as part of the same workday rather than triggering a false `0,0 timers hvile` `REST_11H` violation, while still enforcing `>= 11 hours` (`660` min) daily rest between the end of one workday's last shift and the start of the next workday's shift (and keeping `SHIFT_CONFLICT` for actual overlaps)
- [X] T172 [US-05] [US-10] [US-16] Add/update unit & integration tests covering `T170`–`T171` (`backend/tests/unit/rules/test_labour_law.py`, `backend/tests/integration/test_chat_announcements_notifications.py`, `backend/tests/contract/test_openapi_sync.py`, `frontend/tests/`), rebuild containers, and verify `ruff`, `pytest`, `npm test`, and `tsc --noEmit && vite build` all pass

---

## Phase 30: Runde 7 Fejlrettelser — Sammenhængende Vagter i Teamoversigt & Push-abonnement pr. Bruger (`T173`–`T175`)

**Purpose**: Resolve the 2 newly reported findings in `context/team/mistakes/noter_til_vores_system_der_skal_rettes_op_på.md` (lines 95–97): merge adjacent same-day shifts visually in *Teamoversigt*, and unbind/rebind Web Push subscriptions on logout and user switch so shared devices never receive the previous user's notifications.

- [X] T173 [US-07] [US-13] Visually merge adjacent/contiguous non-sick shifts for the same employee on the same `local_date` inside `frontend/src/pages/TeamoversigtPage.tsx` across Day, Week, and Month views (e.g. `10:00–14:30` + `14:30–19:00` renders as one single entry `10:00–19:00` with combined shift-type/break summary so an employee never appears twice on the same day after claiming an adjacent shift), while keeping the underlying database `shifts` rows separate so sick-report reversal, shift checklists, and shift chat threads remain intact
- [X] T174 [US-02] [US-16] Bind browser/device W3C Web Push subscriptions strictly to the active authenticated user (`backend/src/bodyshift/presentation/api/routes/notifications.py`, `backend/src/bodyshift/business/services/notification_service.py`, `specs/001-bodyshift-mvp/contracts/openapi.yaml`, `frontend/src/api/client.ts`, `frontend/src/context/AuthContext.tsx`, `frontend/src/context/NotificationContext.tsx`, `frontend/src/pages/IndstillingerPage.tsx`): expose `DELETE /api/v1/notifications/push-subscriptions` to remove the current device's `endpoint` on `AuthContext.signOut()` (plus unsubscribe or clear stale device binding), and automatically re-sync any active `PushManager` subscription to the newly authenticated user on login/session restore when `web_push_enabled` is true so switching accounts (e.g. *Butikschef* Anna → *Butiksmedarbejder* Freja) on the same phone/browser never delivers manager push alerts to Freja
- [X] T175 [US-07] [US-16] Add/update backend & frontend tests covering `T173`–`T174` (`backend/tests/integration/test_chat_announcements_notifications.py`, `backend/tests/contract/test_openapi_sync.py`, `backend/tests/security/test_rbac_gdpr_revocation.py`, `frontend/tests/`), rebuild containers, and verify `ruff`, `pytest`, `npm test`, and `tsc --noEmit && vite build` all pass

---

## Phase 31: Tænke-højt-test Forbedringer — Navngivning, Slanket Forside m. Direkte Stempel, Udvidet Vagtoversigt, Datogrupperet Lønkontrol & December-seed (`T176`–`T182`)

**Purpose**: Implement all usability-test findings and team decisions from `context/team/Brugertest/brugertest-resultater.md` across navigation labels, streamlined home shift cards with inline today clock-in/out, employee-first *Vagtoversigt* with full shift detail modal, date-grouped *Lønkontrol & eksport*, animated auto-fill feedback, enriched December `time_entries` seed data, and full cross-artefact consistency.

- [X] T176 [US-03] [US-07] [US-10] [US-16] Rename navigation & page titles consistently across `frontend/src/components/AppShell.tsx`, `frontend/src/App.tsx`, `frontend/src/pages/UtilgaengelighedPage.tsx`, `frontend/src/pages/TeamoversigtPage.tsx`, `frontend/src/pages/VagtOgTeamChatPage.tsx`, `frontend/src/pages/FravaerskalenderPage.tsx`, and `backend/src/bodyshift/business/services/planning_service.py`: *"Utilgængelighed"* → **"Fraværsanmodning"** (both employee and manager), *"Teamoversigt"* → **"Vagtoversigt"**, and *"Vagt- og teamchat"* → **"Chat"** (keeping mobile bottom-bar label *"Timer"* and existing route paths intact with route aliases `/vagtoversigt` and `/fravaersanmodning`); default *Ledige vagter & bytte* (`frontend/src/pages/LedigeVagterOgByttePage.tsx`) to the **"Nyt bytte"** tab for non-manager employees (preserving *"Afventer godkendelse"* for *Butikschef*) with optional `?tab=NEW&shiftId=...` preselection; and add a ~1.5 s animated calculation loading state (`autoFilling`) on **"Auto-udfyld kladde"** in `frontend/src/pages/PlanlaeggerPage.tsx`
- [X] T177 [US-07] [US-18] Streamline *"Min vagtplan"* (`frontend/src/pages/MinVagtplanPage.tsx`) into compact, elongated shift rows (preserving top 3 KPI cards and *Synkronisér kalender* `.ics` modal while trimming redundant explanatory text and removing co-worker chips, *Vagtchat*, and *Meld syg* from the front-page row): display date, time window, shift type pill, break, and a compact *"Tjekliste"* modal trigger; render an unmistakable tinted **"Stempel ind" / "Stempel ud"** button (and completed status label once clocked out) on the right side of today's shift row only (`clockInTimeEntry`, `clockOutTimeEntry`, `fetchTimeEntries`); and make clicking the shift row navigate directly to that shift inside *Vagtoversigt* (`/teamoversigt?date=YYYY-MM-DD&shiftId=...`)
- [X] T178 [US-07] [US-10] [US-12] [US-17] Expand **"Vagtoversigt"** (`frontend/src/pages/TeamoversigtPage.tsx`): default the employee filter to **"Kun mine vagter"** (`MINE`) for `BUTIKSMEDARBEJDER` users (with dropdown switching to any colleague or *"Alle i teamet"*) and **"Alle i teamet"** (`ALL`) for `BUTIKSCHEF`; make every shift card clickable (plus `?date=...&shiftId=...` auto-open) to launch an accessible native `<dialog>` shift-detail modal containing full shift details, overlapping co-workers + competencies (computed GDPR-safely from published day shifts), break duration, `ShiftChecklistHandoverPanel`, *Vagtchat* link, and—for own upcoming shifts—direct **"Byt vagt"** (`/vagtbytte?tab=NEW&shiftId=...`) and **"Meld syg"** (`createSickReport` flow) actions
- [X] T179 [US-19] Simplify **"Lønkontrol & eksport"** (`frontend/src/pages/LoenkontrolOgEksportPage.tsx`): default `statusFilter` to **"Kræver kontrol"** (`ACTION_NEEDED`) whenever unresolved entries exist in the selected period (falling back to *"Alle"* when `0` entries require control), hide the 1-click *"Godkend"* button on already-approved (`GODKENDT`, including `AUTO_WITHIN_5M`) entries so only actionable registrations show *"Godkend"*, sort entries chronologically and group both *"Kræver kontrol"* and *"Alle"* under clear Danish date headers (skipping auto-approved days under *"Kræver kontrol"*), compact the KPI strip and per-row supplement breakdown (expandable details), and wrap *"Normtimer og estimeret lønbudget"* (`ScheduleBudgetPanel`) inside a collapsed-by-default `<details>` disclosure at the bottom; plus enforce explicit IME-safe `Enter` to submit (`requestSubmit()`) in `LoginPage.tsx` and `ChangePasswordPage.tsx`
- [X] T180 [US-18] [US-19] Enrich December / current-month `time_entries` in `backend/src/bodyshift/data/seed.py`: seed completed past-day time entries (`d < today`) across all 8 `BUTIKSMEDARBEJDER` employees (mostly `GODKENDT` / `AUTO_WITHIN_5M`, plus `AFVENTER_GODKENDELSE` deviations placed across at least two distinct past dates when available so *"Kræver kontrol"* demonstrates multi-date filtering), and update `backend/tests/unit/test_batch3_foundation.py` seed assertions
- [X] T181 [All] Update cross-artefact specifications & team documentation (`specs/001-bodyshift-mvp/spec.md`, `specs/001-bodyshift-mvp/plan.md`, `specs/001-bodyshift-mvp/quickstart.md`, `specs/001-bodyshift-mvp/contracts/realtime-and-external-interfaces.md`, `context/team/implementerings-batches.md`, `context/team/User Story.md`, `context/team/Brugertest/taenke-hoejt-test-manuskript.md`, `docs/prompt-log.md`, `README.md`) to maintain a coherent red thread
- [X] T182 [All] Add/update frontend & backend tests covering `T176`–`T180` (`frontend/tests/batch35.test.mjs`, `frontend/tests/batch31.test.mjs`, `frontend/tests/batch34.test.mjs`, `backend/tests/`), and verify `ruff check`, `pytest`, `npm test`, and `npm run build` all pass

---

## Dependencies & Execution Order

### Phase & Wave Dependencies

- **Phase 1 (Setup)**: No dependencies — can start immediately.
- **Phase 2 (Foundational)**: Depends on Phase 1 completion — **BLOCKS** all user stories.
- **Wave 1A (`US-01`–`US-07`, Phases 3–9)**: Depends on Phase 2 completion.
  - `US-01` (Phase 3) and `US-02` (Phase 4) can proceed in parallel once Phase 2 is complete (implement `T029` `AuthService` wiring into `deps.py` before running end-to-end `/auth/login` HTTP tests in `T032`; `T027` uses a direct session fixture and verifies DB-level revocation).
  - `US-03` (Phase 5) and `US-04` (Phase 6) can proceed in parallel after Phase 2 (`US-04` reads `unavailability_records` from `US-03` for planner overlay).
  - `US-05` (Phase 7) builds on `US-04` (`ScheduleService` & `PlanlaeggerPage.tsx`).
  - `US-06` (Phase 8) builds on `US-04` + `US-05` (publishing validated schedules).
  - `US-07` (Phase 9) builds on `US-06` (viewing & syncing published SSOT schedules).
- **Wave 1B (`US-10`–`US-16`, Phases 10–16)**: Depends on Wave 1A (`US-05` rule engine, `US-06` published shifts, `US-07` `.ics` tombstones).
  - `US-10` → `US-11` (swap creation/colleague response → manager approval).
  - `US-12` → `US-13` (acute sickness reporting → 1-click release into `US-10` marketplace).
  - `US-14` builds on `US-10` (for `"Overtag"` action) and runs in parallel with `US-15` (announcements) and `US-16` (1-to-1/group chat & Web Push).
- **Wave 1C (`US-18`–`US-19`, Phases 17–18)**: Depends on Wave 1A (`US-06` published shifts, `US-04` `danish_holidays.py`) — can start in parallel with Wave 1B if staffed!
  - `US-18` → `US-19` (clock-in/out & deviations → manager approval & `salary.dk` CSV export).
- **Wave 2 (`US-08`, `US-09`, Phases 19–20)**: Depends on Wave 1A (`US-03`, `US-04`, `US-05`) and `salary_csv.py` (T111) for budget supplement calculations. `US-08` and `US-09` are independent of each other.
- **Wave 3 (`US-17`, Phase 21)**: Depends on Wave 1A (`US-04`, `US-07`). Independent of Wave 1B/1C/2.
- **Phase 22 (Polish & Deliverables)**: Depends on all desired waves being complete (contract & security tests T134–T135 may also be run at the Wave 1C MVP checkpoint).

### Within Each User Story

1. Data repositories & Pydantic DTO schemas (`[P]` where separate files)
2. Business rules / exporters / use-case services
3. Presentation API routes & registration in `main.py`
4. Mobile-first / desktop Danish React UI pages & components
5. Automated unit / integration / security tests (`pytest` MUST pass before committing)

### Parallel Opportunities

- **Phase 1**: `T002`, `T003`, `T004`, `T005`, `T006`, `T007` all touch distinct config/container files and can run in parallel.
- **Phase 2**: `T012`, `T013`, `T014` (exceptions & independent repos) and `T020`, `T021` (test harness & frontend shell) can run in parallel.
- **Across Waves**: Once Wave 1A completes, one developer can implement **Wave 1B swaps/sickness (`US-10`–`US-13`)**, a second developer can implement **Wave 1B chat/announcements/push (`US-14`–`US-16`)**, and a third developer can implement **Wave 1C time tracking & payroll (`US-18`–`US-19`)** concurrently with minimal merge overlap.

---

## Parallel Example: User Story US-05 (Labour-Law & Competency Engine)

```bash
# Launch independent pure-Python rule modules in parallel:
Task T047: "Implement 5 statutory Danish labour-law rules in backend/src/bodyshift/business/rules/labour_law.py"
Task T048: "Implement 2 store competency rules in backend/src/bodyshift/business/rules/competencies.py"

# After T049 wires engine.py, launch independent unit test suites in parallel:
Task T053: "Boundary unit tests for 11h, 6d, 48h/17w, >=6h break & conflicts in backend/tests/unit/rules/test_labour_law.py"
Task T054: "Unit tests for keyholder 30m & solo Nyansat rules in backend/tests/unit/rules/test_competencies.py"
```

---

## Implementation Strategy

### MVP First — Wave 1 (16 Must Have Stories: `US-01`–`US-07`, `US-10`–`US-16`, `US-18`–`US-19`)

1. Complete **Phase 1 (Setup)** + **Phase 2 (Foundational)** → verify `docker compose up` & `test_layer_boundaries.py`.
2. Complete **Wave 1A (`US-01`–`US-07`)** → **STOP & VALIDATE**: Digital SSOT schedule + 7-rule engine + mobile view + `.ics` feed replace the paper calendar.
3. Complete **Wave 1B (`US-10`–`US-16`)** → **STOP & VALIDATE**: Pre-validated swaps, acute sickness, contextual shift chat, announcement board, and quiet-mode Web Push fully retire WhatsApp.
4. Complete **Wave 1C (`US-18`–`US-19`)** + run `T134`–`T135` (OpenAPI parity & full `401`/`403`/GDPR security suite) → **STOP & VALIDATE**: Complete, legally compliant, production-ready MVP.

### Incremental Delivery — Wave 2 & Wave 3

5. Add **Wave 2 (`US-08`, `US-09`)** → multi-week templates, live norm/budget tracker, and consolidated absence calendar.
6. Add **Wave 3 (`US-17`)** → shift-type checklists and handover notes.
7. Complete **Phase 22 (Polish & Deliverables)** → `README.md` (`D2`), `CONTRIBUTE.md` (`D3`), `docs/prompt-log.md` (`D9`), `quickstart.md` E2E & backup/restore run, and `/speckit-converge` report (`D8`) ahead of the `2026-12-16 12:00` exam deadline.

---

## Notes

- Execute **one task or small cohesive batch at a time** (Principle X); approve the agent's change summary against passing `pytest` suites and ongoing manual verification before committing to `main`.
- Reference task IDs in commit messages (e.g., `feat(T047): enforce 11-hour rest and 48h/17w rules in labour_law.py`).
- Before starting `/speckit-implement`, run `/speckit-checklist` and `/speckit-analyze` per Constitution Phase Gates to verify cross-artefact consistency.
