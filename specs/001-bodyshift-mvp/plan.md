# Implementation Plan: BodyShift — Unified Shift Scheduling, Swap, Chat & Time-Tracking Platform

**Branch**: `main` (`specs/001-bodyshift-mvp`) | **Date**: 2026-11-30 | **Spec**: [spec.md](./spec.md)  
**Input**: Feature specification from `/specs/001-bodyshift-mvp/spec.md` and governance from `/.specify/memory/constitution.md` (v1.2.0)

---

## Summary

**BodyShift** replaces the physical backroom paper schedule and private WhatsApp group chat at **The Body Shop (Frederiksberg Centret)** with a single, legally compliant internal web platform serving both **Butikschef** (remote owner-manager) and **Butiksmedarbejder** (full-time/part-time floor staff, 18+).

Technically, BodyShift is built as a **strict three-layer Python 3.13 / FastAPI backend** (`presentation → business → data`) backed by **PostgreSQL 17** as the ACID Single Source of Truth (`SSOT`), paired with a **mobile-first React + TypeScript + Vite + Tailwind CSS Progressive Web App (PWA)** served behind **Nginx**, documented via an **OpenAPI 3.0.3** contract and dedicated **Swagger UI** container, and started from a fresh clone with one command (`docker compose up`). Implementation is structured into three MoSCoW delivery waves covering all 19 Danish user stories (`US-01`–`US-19`), with Wave 1 (`16 Must Have`) subdivided into three vertical sub-waves (`Wave 1A`, `Wave 1B`, `Wave 1C`) followed by Wave 2 (`US-08`, `US-09`) and Wave 3 (`US-17`).

---

## Technical Context

**Language/Version**: Backend: `Python 3.13`; Frontend: `TypeScript 5.x` (built on `Node 22-alpine`, served by `nginx:1.27-alpine`)  
**Primary Dependencies**: Backend: `FastAPI`, `Uvicorn`, `Pydantic v2`, `psycopg[binary] >= 3.2` + `psycopg_pool`, `pwdlib[argon2]`, `pywebpush`; Frontend: `React 19`, `React Router`, `Vite`, `Tailwind CSS`, `Lucide Icons`  
**Storage**: `PostgreSQL 17` (`postgres:17-alpine`) on persistent named Docker volume `bodyshift_pgdata` (`SSOT`)  
**Testing**: `pytest`, `pytest-asyncio`, `httpx` (`ASGITransport` + WebSocket test client), AST 3-layer boundary verifier, OpenAPI 3.0.3 contract parity test, RBAC (`401` vs. `403`) & GDPR security suite  
**Target Platform**: Docker & Docker Compose (`linux/amd64` & `linux/arm64` containers); responsive Web/PWA on iOS/Android smartphones and desktop/tablet browsers  
**Project Type**: Containerised full-stack web application (`frontend` PWA + 3-layer `backend` REST/WebSocket API + `db` + `swagger-ui`)  
**Performance Goals**: Schedule views, real-time compliance checks, and chat history respond in **`< 2.0 seconds`** (`SC-001`); `salary.dk` CSV export completes in **`< 3.0 seconds`** (`SC-002`); deactivation access revocation in **`< 1.0 second`** (`SC-005`)  
**Constraints**: All UI/validation/export text in **Danish** and all code/engineering artefacts in **English** (Principle II); zero private phone numbers collected/exposed (`FR-005`); zero secrets in Git (`T2 › 9`); 100 % local runnable via `docker compose up` without external email/OAuth servers  
**Scale/Scope**: Single independent retail store (~5–25 active employees, ~200–400 shifts/month, 19 user stories across 5 epics `E1`–`E5`)

---

## Constitution Check

*GATE: Evaluated before Phase 0 research and re-verified after Phase 1 design (`data-model.md`, `contracts/`, `quickstart.md`). Zero violations.*

| Gate | Principle & Requirement | Pre-Research | Post-Design Verification |
|---|---|---|---|
| **I** | `spec.md` clarified (`OQ-1`–`OQ-3`), `plan.md` & `tasks.md` precede code, MoSCoW waves planned | **PASS** | **PASS** — `OQ-1`–`OQ-3` resolved in `spec.md`; `OQ-4`–`OQ-5` resolved in `research.md` & Sections 1 & 5 below; Wave 1/2/3 roadmap defined in Section 7. |
| **II** | 19 Danish INVEST stories with Given/When/Then; 2 internal target groups; Danish UI / English engineering docs | **PASS** | **PASS** — `US-01`–`US-19` intact in `spec.md`; all error messages, status enums, and CSV headers in `openapi.yaml` are Danish while engineering docs/code are English. |
| **III** | Strict 3-layer backend (`presentation → business → data`) with downward-only calls + current architecture analysis (`T2 › 1`) | **PASS** | **PASS** — Every backend module is assigned to exactly one layer in Project Structure; `data/` has zero upward imports; AST test `test_layer_boundaries.py` enforces compliance; AS-IS baseline documented in Section 1. |
| **IV** | Versioned `/api/v1` REST/JSON + cookie-authenticated WebSockets; synced OpenAPI 3.0 + Docker Swagger UI; clean `.ics`, CSV & Web Push boundaries | **PASS** | **PASS** — Canonical OpenAPI `3.0.3` spec in `contracts/openapi.yaml`, mounted into `swagger-ui` container and checked by `test_openapi_sync.py`; `/ws`, `.ics`, Web Push & CSV specified in `contracts/realtime-and-external-interfaces.md`. |
| **V** | PostgreSQL 17 SSOT, auto schema/seed on `docker compose up`, named volume, `pg_dump`/`pg_restore`, clean DB outage UX | **PASS** | **PASS** — All 31 tables reside in PostgreSQL 17 (`data-model.md`) on `bodyshift_pgdata`; DB unavailability returns `503` Danish banner without wiping client form state. |
| **VI** | All 9 Danish labour-law, competency & store rules, immutable override logs, and statutory time tracking enforced once in `business/rules/` | **PASS** | **PASS** — Deterministic `Europe/Copenhagen` algorithms specified in `research.md › R-09` (plus Batch 27 `MIN_STAFFING_2` & `SHIFT_TYPE_HOURS`) and backed by `compliance_overrides`, `time_entries` (`uq_time_entries_single_open_clockin`), and `time_entry_audit_logs`. |
| **VII** | `HttpOnly` PostgreSQL sessions, `Argon2id`, instant offboarding revocation, strict `401` vs. `403`, GDPR field protection, zero secrets in Git | **PASS** | **PASS** — No phone column exists in `employees`; `EmployeeColleagueSummary` omits `hourly_wage_dkk`; deactivation wipes `sessions`, closes WebSockets (`4401`), and nulls `calendar_token`. |
| **VIII** | Mobile-first React/TS/Tailwind PWA in Nginx + single-command `docker compose up` with healthchecks & internal network | **PASS** | **PASS** — 4-service `docker-compose.yml` topology (`db`, `backend`, `frontend`, `swagger-ui`) with `service_healthy` startup ordering and single-origin proxy on `:8080`. |
| **IX** | `pytest` rule boundary unit tests, OpenAPI contract tests, WebSocket tests, and `401`/`403`/GDPR security tests | **PASS** | **PASS** — Dedicated test directories mapped in Project Structure and runnable via `quickstart.md`. |
| **X** | Major architecture decisions with rationale + ≥1 AI decision reviewed/modified + biggest weakness + `docs/prompt-log.md` | **PASS** | **PASS** — Recorded in `research.md` (`R-01`–`R-10`) and summarised in Section 6 below; `docs/prompt-log.md` included in deliverables. |

---

## 1. Current Store Architecture Analysis (`OQ-5`, `T1`, `T2 › 1`)

### 1.1 Discovery & Verification Method
The store's current architecture was uncovered through qualitative informant inquiry via **Jasmina** (employee at **The Body Shop, Frederiksberg Centret**), owner context for **Anna Jacobsen** (sole owner who bought the store out of The Body Shop chain and manages administration remotely from the **Faroe Islands**), and two empirical workplace observations (`Fase 1 - Research.png`):
- **Observation 1**: An employee failed to show up for a shift because a schedule change agreed in WhatsApp was missed amidst general chat messages while outdated photos of the paper calendar circulated.
- **Observation 2**: Extra shifts agreed on WhatsApp were never handwritten onto the backroom paper calendar (or handwriting was unreadable at month-end), resulting in unpaid extra hours in `salary.dk`.

Findings were triangulated across `SIPOC.png`, `BME.png`, the three AS-IS BPMN models (`fase-1`–`fase-3`), and both personas' user journeys (*Freja Lindholm* & *Anna Jacobsen*).

### 1.2 Current Decisions, Boundaries & Conventions
- **Current Architectural Decisions (`decisions`)**:
  - *Fragmented zero-license tools*: Monthly scheduling is drafted on a physical **paper calendar** hung in the Frederiksberg Centret backroom, photographed with a smartphone, and distributed in a **private WhatsApp group**. Payroll disbursement uses **`salary.dk`** alongside an external bookkeeper.
  - *Tacit rule evaluation*: Compliance with Danish labour law (11-hour rest, weekly day off, 48-hour average, breaks) and floor competencies (*Åbne-/lukkeansvarlig*, *Nyansat* supervision) relies entirely on Anna's memory.
  - *Human proxy bottleneck*: Living on the Faroe Islands, Anna cannot physically edit the master paper calendar in Frederiksberg Centret and must ask on-site staff to write changes by hand and re-photograph the sheet.
- **Current System Boundaries (`boundaries`)**:
  - *The Body Shop Central Warehouse & In-Store POS*: External supply/sales systems that remain **unchanged and out of scope**, interfacing only organisationally via delivery times (`Vareopfyldning` shifts) and campaign announcements (`US-15`).
  - *Consumer WhatsApp Cloud*: Currently handles wishes, schedule distribution, shift swaps, and sick coordination outside employer GDPR control (**retired and replaced** by BodyShift).
  - *`salary.dk` & External Bookkeeper*: Downstream payroll System of Record (**preserved** and integrated via BodyShift's validated UTF-8 BOM CSV export).
- **Store Conventions BodyShift Must Respect (`conventions`)**:
  1. Calendar-month pay periods (`1st–last day of month`) and `salary.dk` semicolon/comma CSV import conventions.
  2. 4-week advance schedule planning horizon with pre-planning wish deadlines.
  3. Adult (`18+`) full-time/part-time contracts, the store's 3 competency tags (*Åbne-/lukkeansvarlig*, *Erfaren*, *Nyansat*), and 4 shift types (*Åbnevagt*, *Mellemvagt*, *Lukkevagt*, *Vareopfyldning*).
  4. Location-independent web access (Faroe Islands ↔ Frederiksberg) and employee BYOD smartphones without sharing private phone numbers.

---

## 2. System Architecture & End-to-End Request Trace (`T2 › 3, 4, 5, 8`)

### 2.1 Container & Component Architecture Diagram

```mermaid
flowchart TB
    subgraph Clients["External Clients & Store Actors"]
        EmpMobile["Butiksmedarbejder Smartphone<br/>(React/TS/Tailwind PWA + Service Worker)"]
        MgrDesktop["Butikschef Desktop / Mobile<br/>(Remote Browser – Faroe Islands / Store)"]
        DevBrowser["Developer / Client Browser<br/>(OpenAPI Contract Consumer)"]
        ExtCal["Apple / Google Calendar<br/>(RFC 5545 .ics Pull)"]
        PushSvc["Browser Push Service<br/>(W3C Web Push / VAPID)"]
        SalaryDK["salary.dk & Bookkeeper<br/>(UTF-8 BOM CSV Upload)"]
    end

    subgraph DockerHost["Docker Compose Stack (bodyshift_internal bridge network)"]
        Nginx["frontend container: Nginx (:8080 -> :80)<br/>Serves Static PWA Bundle + Reverse Proxy (/api, /ws)"]
        Swagger["swagger-ui container (:8081 -> :8080)<br/>Serves contracts/openapi.yaml (read-only)"]

        subgraph Backend["backend container: Python 3.13 + FastAPI / Uvicorn (:8000 internal)"]
            direction TB
            Pres["1. Presentation Layer (bodyshift.presentation)<br/>17 REST Routers (/api/v1) · WebSocket (/ws) · Pydantic DTOs · 401/403 RBAC"]
            Biz["2. Business Layer (bodyshift.business)<br/>17 Use-Case Services · 9-Rule Danish Labour-Law, Competency & Store Engine<br/>Supplement/CSV Builder · RFC 5545 .ics Builder · Quiet-Mode Notification Service"]
            Data["3. Data Layer (bodyshift.data)<br/>UnitOfWork TX · 13 Parameterised psycopg Repositories · W3C Web Push Gateway"]
            Pres --> Biz
            Biz --> Data
        end

        DB[("db container: PostgreSQL 17 (:5432 internal · pg_isready)<br/>SSOT (31 tables in total) + Named Volume (bodyshift_pgdata)")]
        Data -->|"TCP :5432 · depends_on: db (service_healthy)"| DB
    end

    EmpMobile <-->|"HTTP(S) / REST + WS(S) (HttpOnly Cookie · TLS 1.3 in prod)"| Nginx
    MgrDesktop <-->|"HTTP(S) / REST + WS(S) (HttpOnly Cookie · TLS 1.3 in prod)"| Nginx
    DevBrowser -.->|"API Docs (HTTP :8081)"| Swagger
    ExtCal -->|"GET /api/v1/calendar/{token}.ics"| Nginx
    MgrDesktop -.->|"Downloads CSV -> Uploads"| SalaryDK
    Nginx -->|"Internal proxy (/api, /ws) · depends_on: backend"| Pres
    Data -->|"Encrypted VAPID Push (RFC 8292)"| PushSvc
    PushSvc -.->|"OS Pop-up Alert"| EmpMobile
```

### 2.2 End-to-End Request Trace (`T2 › 3`)
**Traced Action**: *Butikschef* Anna clicks **"Godkend"** on a colleague-accepted shift swap (`US-11`) in her browser:
1. **Browser (PWA)**: `fetch('/api/v1/swap-requests/{swap_id}/manager-decision', { method: 'POST', credentials: 'include', body: '{"decision":"GODKEND"}' })` sends the request with the `bodyshift_session` `HttpOnly` cookie to `:8080`.
2. **Nginx (`frontend` container)**: Matches `location /api/` and proxies the HTTP request over the internal Docker network to `http://backend:8000/api/v1/swap-requests/{swap_id}/manager-decision`.
3. **Presentation Layer (`presentation/api/routes/swaps.py`)**:
   - Validates JSON body via Pydantic `SwapDecisionRequest`.
   - Runs `get_current_user` (hashes cookie token, verifies active session & `is_active = TRUE` via `AuthService`, else returns `401 Unauthorized`) followed by `require_manager` (verifies `role == 'BUTIKSCHEF'`, else returns `403 Forbidden`).
   - Calls `swap_service.decide_swap(manager_id=..., swap_id=..., decision='GODKEND', override=None)`.
4. **Business Layer (`business/services/swap_service.py` & `business/rules/engine.py`)**:
   - Opens a transactional `UnitOfWork` and loads the locked swap request, target shift, store opening hours, employee competencies, absences, and 17-week surrounding shifts/time entries.
   - Executes all 9 compliance & store rules (`REST_11H`, `WEEKLY_DAY_OFF`, `MAX_48H_AVG`, `MANDATORY_BREAK_6H`, `SHIFT_CONFLICT`, `KEYHOLDER_COVERAGE`, `NYANSAT_SUPERVISION`, `MIN_STAFFING_2`, `SHIFT_TYPE_HOURS`). If any rule fails without a valid `OverrideInput`, raises `ComplianceViolationError` (mapped to HTTP `409 Conflict` with Danish `ComplianceWarning` items).
5. **Data Layer (`data/repositories/swap_repo.py`, `shift_repo.py`, `notification_repo.py`) & PostgreSQL 17**:
   - Inside a single ACID transaction (`SELECT ... FOR UPDATE` on the `shifts` row to prevent race conditions): updates `shifts.employee_id` to the new colleague, increments `shifts.version` (`SEQUENCE`), resets `open_status = 'NONE'`, inserts a `shift_assignment_tombstone` row for the former assignee's `.ics` feed, sets `swap_requests.status = 'GODKENDT'`, cancels any competing pending requests for the same shift (`ANNULLERET`), persists Danish `notifications` rows for affected employees, and executes `COMMIT`.
6. **Post-Commit Real-Time Dispatch & HTTP Response**:
   - `NotificationService` pushes `swap.updated`, `shift.updated`, and `notification.created` frames over active WebSockets (`ConnectionManager`) and dispatches W3C Web Push notifications respecting quiet-mode settings via the Layer 3 `webpush_gateway`.
   - Presentation serialises the updated swap DTO as `200 OK` JSON through Nginx back to Anna's browser, which updates the UI state immediately (`< 2s` total round-trip).

---

## 3. Project Structure

### Documentation (this feature)

```text
specs/001-bodyshift-mvp/
├── spec.md                                      # Clarified MVP specification (US-01–US-19)
├── plan.md                                      # This architecture & implementation plan
├── research.md                                  # Phase 0 architecture research & decisions (R-01–R-10)
├── data-model.md                                # Phase 1 PostgreSQL 17 schema, ER diagram & state machines
├── quickstart.md                                # Phase 1 one-command startup & E2E validation guide
├── contracts/
│   ├── openapi.yaml                             # Canonical OpenAPI 3.0.3 REST contract
│   └── realtime-and-external-interfaces.md      # WebSocket (/ws), Web Push, .ics & salary.dk CSV contracts
├── checklists/
│   ├── requirements.md                          # Spec quality checklist
│   └── pre-implement.md                         # Pre-implementation readiness, compliance & UX checklist
└── tasks.md                                     # Phase 2 wave-ordered task list (created by /speckit-tasks)
```

### Source Code (repository root)

```text
docker-compose.yml                               # 4-service stack: db, backend, frontend (Nginx), swagger-ui
.env.example                                     # Documented non-secret placeholders (committed)
README.md                                        # Architecture diagram, request trace, DB backup & secret rotation (D2)
CONTRIBUTE.md                                    # Dev workflow, pytest commands, commit rules & model guide (D3)
docs/
├── prompt-log.md                                # Curated key prompts, Gemini 4 models & AI decision reviews (D9)
├── converge-report.md                           # Final Converge verification audit (D8)
└── to-be-arkitekturdiagram.png                  # High-resolution TO-BE container, 3-layer & integration diagram

backend/
├── Dockerfile
├── pyproject.toml
├── src/
│   └── bodyshift/
│       ├── main.py                              # FastAPI app bootstrap, lifespan DB init & OpenAPI 3.0.3 pin
│       ├── config.py                            # Environment variable settings loader
│       ├── presentation/                        # LAYER 1: HTTP, WebSockets, DTOs & 401/403 RBAC ONLY
│       │   ├── deps.py                          # Cookie session auth (401) & role/ownership guards (403)
│       │   ├── errors.py                        # Domain exception -> Danish HTTP JSON status mapper (409/422/503)
│       │   ├── ws/
│       │   │   ├── manager.py                   # In-memory WebSocket ConnectionManager & revocation closer
│       │   │   └── router.py                    # /ws cookie-authenticated WebSocket endpoint
│       │   ├── schemas/                         # Pydantic v2 request/response DTOs (colleague vs. manager views)
│       │   └── api/routes/                      # /api/v1 routers: auth, employees, store_settings,
│       │                                        #   planning_periods, unavailability, schedules, shifts,
│       │                                        #   templates, swaps, sick_reports, chat, announcements,
│       │                                        #   notifications, time_entries, payroll, calendar, health
│       ├── business/                            # LAYER 2: Domain Services, Rule Engine & Export Builders ONLY
│       │   ├── exceptions.py                    # Pure domain exceptions (no HTTP/FastAPI imports)
│       │   ├── rules/
│       │   │   ├── danish_holidays.py           # Deterministic Danish public-holiday calculator
│       │   │   ├── labour_law.py                # 11h rest, weekly day off, 48h/17w rolling avg, >=6h break, conflicts
│       │   │   ├── competencies.py              # Opening/closing keyholder (30m) & Nyansat supervision checks
│       │   │   └── engine.py                    # Unified compliance & store opening-hour gap evaluator
│       │   ├── exporters/
│       │   │   ├── ics_builder.py               # RFC 5545 VCALENDAR + VTIMEZONE + STATUS:CANCELLED tombstones
│       │   │   └── salary_csv.py                # Supplement slicer (+29/+52/+58 kr./t) & UTF-8 BOM CSV builder
│       │   └── services/                        # 17 services: health, auth, session, employee, store_settings,
│       │                                        #   planning, schedule, auto_schedule, template, swap, sick_leave,
│       │                                        #   chat, announcement, notification (quiet-mode orchestration),
│       │                                        #   checklist, time_tracking, payroll
│       └── data/                                # LAYER 3: PostgreSQL Pool, Transactions, SQL & External Network I/O
│           ├── db.py                            # psycopg_pool management & health probe
│           ├── uow.py                           # Transactional UnitOfWork context manager
│           ├── records.py                       # Plain-Python persistence dataclasses (no upward imports)
│           ├── webpush_gateway.py               # Outbound W3C Web Push (pywebpush / RFC 8292 VAPID) HTTP gateway
│           ├── sql/
│           │   └── 001_schema.sql               # Idempotent PostgreSQL 17 DDL & indexes (31 tables)
│           ├── seed.py                          # Realistic Frederiksberg Centret 9-user December seed runner
│           └── repositories/                    # 13 parameterised SQL repositories for all domain tables
└── tests/
    ├── architecture/
    │   └── test_layer_boundaries.py             # AST verification of presentation -> business -> data
    ├── unit/
    │   ├── rules/                               # Boundary tests: 10h59m vs 11h00m, 6 vs 7 days, 48h/17w, >=6h, competencies
    │   └── exporters/                           # Supplement math, UTF-8 BOM CSV & RFC 5545 .ics unit tests
    ├── contract/
    │   └── test_openapi_sync.py                 # Verifies live FastAPI schema matches contracts/openapi.yaml
    ├── integration/                             # End-to-end API + WebSocket workflow tests across US-01–US-19
    └── security/
        └── test_rbac_gdpr_revocation.py         # 401 vs 403 matrix, zero phone/wage leaks & instant deactivation

frontend/
├── Dockerfile                                   # Multi-stage Node 22 build -> Nginx 1.27 runtime
├── nginx.conf                                   # SPA fallback + /api/v1 & /ws reverse proxy to backend:8000
├── package.json
├── public/
│   ├── manifest.webmanifest                     # Installable mobile PWA metadata (Danish)
│   └── sw.js                                    # Service Worker for W3C Web Push OS notification pop-ups
└── src/
    ├── api/                                     # Typed /api/v1 fetch client (credentials: 'include') & WS hook
    ├── context/                                 # Auth/role state & real-time notification/toast context
    ├── components/                              # Mobile bottom nav, desktop manager sidebar, shift cards,
    │                                            #   Danish rule warning modal + override form, connection banner
    └── pages/                                   # Login/ChangePassword, MinVagtplan, Teamoversigt (Vagtoversigt), Utilgaengelighed (Fraværsanmodning),
                                                 #   Planlaegger, Fravaerskalender, LedigeVagterOgBytte, VagtOgTeamChat,
                                                 #   Opslagstavle, StempelOgTimer, LoenkontrolOgEksport, Medarbejdere, Indstillinger
```

**Structure Decision**: A two-application monorepo (`backend/` + `frontend/`) orchestrated by root `docker-compose.yml` cleanly separates the mobile-first React PWA from the Python backend, while `backend/src/bodyshift/{presentation,business,data}` maps 1-to-1 onto the three architectural layers required by `T1`, `T2 › 4`, and Principle III.

---

## 4. REST Design, Worked Endpoint & Versioning Strategy (`T2 › 6`, Principle IV)

- **Worked Endpoint Example — `POST /api/v1/schedules/{schedule_id}/shifts`**:
  - *Resource & URL*: Plural noun hierarchy placing child `shifts` under parent `schedules/{schedule_id}` during creation, and addressing individual shifts at `/api/v1/shifts/{shift_id}` for `PATCH`/`DELETE`.
  - *HTTP Methods & Status Codes*:
    - `201 Created`: Shift passes all shift-level labour-law/competency checks (or includes a valid *Butikschef* `override` with written justification logged in `compliance_overrides`), returning `ShiftRead` (in `KLADDE` mode, incomplete day-level `KEYHOLDER_COVERAGE` is returned as a live `WARNING` and hard-blocked at `POST /schedules/{schedule_id}/publish`).
    - `400 Bad Request` / `422 Unprocessable Entity`: Malformed payload (e.g., `ends_at <= starts_at`).
    - `401 Unauthorized`: Missing, invalid, expired, or deactivated `bodyshift_session` cookie.
    - `403 Forbidden`: Authenticated `BUTIKSMEDARBEJDER` attempting manager schedule mutation.
    - `404 Not Found`: Unknown `schedule_id` or `employee_id`.
    - `409 Conflict`: Unresolved Danish labour-law or competency violation (`ComplianceConflictError` listing exact `rule_code` and Danish `message_da`).
    - `503 Service Unavailable`: PostgreSQL unreachable, returning a clear Danish retry message.
- **API Consumers**: (1) BodyShift React/TypeScript PWA, (2) Apple/Google Calendar servers polling `/api/v1/calendar/{token}.ics`, and (3) Developers/Examiners via Swagger UI (`http://localhost:8081`).
- **Contract Sync Guarantee**: FastAPI is pinned to `openapi_version="3.0.3"`. `backend/tests/contract/test_openapi_sync.py` diffs `app.openapi()` against `specs/001-bodyshift-mvp/contracts/openapi.yaml` on every `pytest` run, preventing undocumented drift.
- **Breaking-Change Versioning Strategy**: Additive changes (new optional fields, new endpoints) remain in `/api/v1`. Breaking changes (renaming/removing fields, altering status semantics, or tightening required inputs) MUST be introduced under `/api/v2/...` routers in `presentation/api/` while keeping `/api/v1/...` adapters active over the shared `business/` services until clients migrate.

---

## 5. Infrastructure, Security, Persistence & Hosting (`T2 › 2, 7, 8, 9`, `OQ-4`)

- **Docker Compose Networking & Startup Order (`T2 › 8`)**:
  - All 4 containers communicate via internal Docker DNS (`db`, `backend`, `frontend`, `swagger-ui`) on `bodyshift_internal`.
  - Only **`8080`** (`frontend` Nginx) and **`8081`** (`swagger-ui`) are published to the host; PostgreSQL (`5432`) and Uvicorn (`8000`) remain unexposed externally.
  - `db` defines a `pg_isready -U bodyshift -d bodyshift` healthcheck; `backend` specifies `depends_on: db: condition: service_healthy`; `frontend` depends on `backend`.
- **Unreliable Network & Database Outage UX (`T2 › 8`)**:
  - Connection timeouts/errors in `data/` map to HTTP `503` with Danish guidance while React preserves unsaved draft/form state in browser memory so work is never silently lost.
- **Data Persistence & Backup (`T2 › 7`)**:
  - `bodyshift_pgdata` named volume retains all SSOT tables across `docker compose down` / restarts; `pg_dump` and `pg_restore` commands are verified in `quickstart.md` and documented in `README.md`.
- **Secrets Hygiene & Leak Rotation (`T2 › 9`)**:
  - Zero real secrets exist in code, Dockerfiles, or Git history. `.env` is gitignored; `.env.example` provides placeholders; `docker-compose.yml` uses clearly marked local-only dev fallbacks (`${POSTGRES_PASSWORD:-bodyshift_local_dev_only}`).
  - If a production secret leaks: rotate `POSTGRES_PASSWORD` / `VAPID_PRIVATE_KEY` in secret storage, run `TRUNCATE TABLE sessions;` (and clear `calendar_token` if needed) to invalidate active tokens immediately, redeploy containers, and inspect `compliance_overrides` / `time_entry_audit_logs`.
- **Smartphone HTTPS & VAPID Lifecycle (`OQ-4`)**:
  - `http://localhost:8080` satisfies W3C Secure Context on laptop browsers; smartphone demos tunnel `:8080` over trusted HTTPS (`cloudflared tunnel --url http://localhost:8080`). Dev VAPID keys auto-initialise into `store_settings` when unset in `.env`.
- **Production Hosting Choice (`T2 › 8`)**:
  - **EU/EEA Cloud VM/Container Hosting** behind TLS 1.3 (not store on-prem), ensuring 24/7 availability for Anna on the Faroe Islands and staff on smartphones, GDPR EU data residency, and automated off-site backups.

---

## 6. AI Architecture Decision Review & Biggest Weakness (`T2 › 10`, Principle X)

- **AI Proposal Modified by the Team**: Standard AI/FastAPI patterns proposed **stateless JWT bearer tokens in `localStorage`** (with `?token=` on WebSockets). Cross-checking against `US-01` (instant deactivation lockout) and `T2 › 9` (XSS & proxy log leakage), the team replaced JWTs with **PostgreSQL-backed server-side sessions in `HttpOnly; SameSite=Lax` cookies**, verified via same-origin Nginx WebSocket handshakes and dedicated revocation tests (`research.md › R-05`).
- **Biggest Architectural Weakness Today**: Active WebSocket connections (`ConnectionManager`) live in single-process memory inside `backend`. While ideal for one store (~5–25 staff), scaling horizontally to multiple backend replicas would drop cross-worker WebSocket broadcasts unless PostgreSQL `LISTEN/NOTIFY` or Redis Pub/Sub is introduced (`research.md › R-10`).

---

## 7. MoSCoW Delivery Waves for `/speckit-tasks` (`Principle I`)

To maintain fast feedback loops and clean parallel work before the `2026-12-16` deadline while strictly preserving the MoSCoW wave hierarchy from `constitution.md`, **Wave 1 (`16 Must Have` stories)** is divided into three sequential, independently verifiable vertical sub-waves (**1A → 1B → 1C**), followed by **Wave 2** and **Wave 3**:

| Wave / Sub-Wave | Priority | User Stories | Core Scope & Runnable Milestone |
|---|---|---|---|
| **Wave 1A: Foundation, Access & Core Scheduling** | *Must Have* (7) | `US-01`–`US-07` | Docker Compose stack (`db`, `backend`, `frontend`, `swagger-ui`), PostgreSQL 17 schema + seed, 3-layer backend skeleton + AST layer-boundary test, `HttpOnly` session auth + `401`/`403` RBAC + instant offboarding (`US-01`, `US-02`), planning periods & unavailability (`US-03`), draft planner + opening-hour gap detection (`US-04`), authoritative Danish labour-law & competency engine (7 core rules, expanded to 9 in Batch 27) + logged override (`US-05`), SSOT publishing (`US-06`), mobile *"Min vagtplan"*, *"Vagtoversigt"* & RFC 5545 `.ics` sync (`US-07`). **Milestone:** Digital SSOT schedule fully replaces the backroom paper calendar. |
| **Wave 1B: Daily Operations — Swaps, Acute Sickness & Real-Time Chat** | *Must Have* (7) | `US-10`–`US-16` | Pre-validated 1-to-1 swaps, handovers & *Ledige vagter* (`US-10`), 1-click *Butikschef* approval with atomic schedule/`.ics` updates & competing-bid cancellation (`US-11`), acute sick reporting (`US-12`), 1-click *"Ledig grundet Sygdom"* release (`US-13`), contextual shift chat with direct *"Overtag"* (`US-14`), operations announcement board with read receipts (`US-15`), 1-to-1/group WebSocket chat (`/ws`) + W3C Web Push & day-off quiet mode (`US-16`). **Milestone:** Private WhatsApp group is 100 % retired. |
| **Wave 1C: Statutory Time Tracking, `salary.dk` Export & Wave 1 Audit** | *Must Have* (2 + QA) | `US-18`–`US-19` | Active clock-in/out (double clock-in prevention, ±5 min auto-approval), deviation submissions & mobile hours view (`US-18`), manager time-control view with supplement math (`+29`/`+52`/`+58 kr./t`), immutable approval lock & hard-blocked `salary.dk` UTF-8 BOM CSV export (`US-19`), plus full Wave 1 verification (complete `401`/`403`/GDPR security suite, OpenAPI 3.0.3 parity test, DB outage `503` test, fresh-clone `docker compose up`). **Milestone:** Complete, production-ready MVP. |
| **Wave 2: Extended Planning & Absence Calendar** | *Should Have* (2) | `US-08`, `US-09` | Multi-week reusable shift templates (`1/2/4` weeks) with immediate rule validation, live employee norm-hours & estimated wage-cost tracker (`US-08`), and consolidated team vacation/absence approval calendar with booking lock (`US-09`). |
| **Wave 3: Floor Routines & Final Exam Deliverables** | *Could Have* (1 + Docs) | `US-17` + `D2`, `D3`, `D8`, `D9` | Shift-type opening/closing checklists & timestamped shift handover notes (`US-17`), plus final `README.md`, `CONTRIBUTE.md`, `docs/prompt-log.md`, and `/speckit-converge` audit report polish. |

---

## Complexity Tracking

> **Zero Constitution Check violations — no waivers or exceptions required.**
