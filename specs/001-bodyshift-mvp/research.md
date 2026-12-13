# Technical Research & Architecture Decisions: BodyShift MVP

**Feature**: `001-bodyshift-mvp`  
**Date**: 2026-11-30  
**Sources**: `constitution.md` (v1.2.0), `specs/001-bodyshift-mvp/spec.md`, `T1`, `T2 › 1–10`, `TM1`–`TM3`, Empirical Store Research (`Fase 1 - Research.png`, Personas & User Journeys)

This Phase 0 artefact resolves all open planning questions (`OQ-4` and `OQ-5` from `constitution.md`), records the architectural rationale and rejected alternatives for every major technology and boundary decision (`T2 › 1–10`, Principle X), documents the AI-proposed decision modified by the team, and identifies the primary remaining production weakness.

---

## R-01: Current Store Architecture Baseline (`OQ-5`, `T1`, `T2 › 1`)

### Discovery & Verification Method
- **Empirical sources**:
  1. Semi-structured informant inquiry and desk research via **Jasmina** (part-time store employee at **The Body Shop, Frederiksberg Centret**), capturing day-to-day scheduling, swap, and payroll practices.
  2. Two verified incident observations from store operations (`Fase 1 - Research.png`, `Brugerrejse - Medarbejder.png`, `Brugerrejse - Butiksejer-chef.png`):
     - **Observation 1 (No-show on shift)**: An employee missed a scheduled shift because a schedule change agreed in the WhatsApp group chat was buried in message noise while outdated camera-roll photos of the paper schedule remained in circulation.
     - **Observation 2 (Missing pay for extra shifts)**: Extra shifts agreed via WhatsApp were never handwritten onto the physical backroom paper calendar (or handwriting was illegible at month-end), causing missing wages in `salary.dk` and manual retroactive corrections.
  3. Owner-manager operational context: **Anna Jacobsen** bought the Frederiksberg Centret store out of The Body Shop chain (operating as an independent owner while still sourcing retail goods from The Body Shop central warehouse) and resides on the **Faroe Islands**, managing administration remotely.
  4. Cross-validation against Danish statutory requirements (Working Environment Act / EU Working Time Directive 11h/48h/weekly-rest rules, GDPR, and the Danish Working-Time Registration Act effective 1 July 2024) and mapped AS-IS BPMN models (`fase-1` through `fase-3`).

### Current Architecture: Decisions, Boundaries & Conventions
- **Decision**: Document the existing store IT landscape as a **decentralised, non-integrated 3-tool ad-hoc setup** (*Physical Paper Calendar* + *Consumer WhatsApp Group* + *External `salary.dk` SaaS*), replace Paper + WhatsApp with BodyShift as the PostgreSQL Single Source of Truth (SSOT), and retain `salary.dk` + the external bookkeeper behind a clean CSV file boundary.
- **Rationale**:
  - **Current Decisions (`decisions`)**: Zero-cost, zero-onboarding tools were chosen organically when the store became independent. Scheduling logic, Danish labour law, and floor competency rules (*Åbne-/lukkeansvarlig*, *Erfaren*, *Nyansat*) live exclusively as tacit knowledge in the owner-manager's head. Because Anna lives on the Faroe Islands, she cannot physically edit the paper schedule in Frederiksberg Centret and relies on in-store employees to transcribe updates onto paper and post new smartphone photos to WhatsApp.
  - **Current Boundaries (`boundaries`)**:
    1. *Supply & Retail POS Boundary (Out of Scope / Unchanged)*: The Body Shop central warehouse (`hovedlager`) and in-store payment terminals (`betalingsterminaler`) operate independently; they influence BodyShift only indirectly via fixed delivery windows (`Vareopfyldning` shift type) and campaign announcements (`US-15`).
    2. *WhatsApp Boundary (Retired & Replaced)*: Meta's consumer cloud currently carries availability wishes, schedule photos, shift swaps, sick-leave coordination, and store announcements, exposing private phone numbers and retaining ex-employees until manually removed (GDPR risk).
    3. *Payroll & Bookkeeping Boundary (Preserved via Structured Export)*: `salary.dk` and the external bookkeeper handle tax (`SKAT`/`eIndkomst`), holiday pay (`FerieKonto`), pension, and `NemKonto` disbursement after Anna manually counts handwritten hours on paper and types them one employee at a time into `salary.dk`.
  - **Conventions & Constraints Respected by BodyShift (`conventions`)**:
    - Calendar-month pay periods (`1st–last day of month`) matching `salary.dk` and bookkeeper cadence.
    - Minimum 4-week advance schedule planning cycle with pre-planning wish deadline.
    - Store workforce model: adult staff (`18+`, 37h full-time and variable part-time norms), 3 competency tags (*Åbne-/lukkeansvarlig*, *Erfaren*, *Nyansat*), and 4 shift types (*Åbnevagt*, *Mellemvagt*, *Lukkevagt*, *Vareopfyldning*).
    - Remote browser accessibility (Faroe Islands ↔ Frederiksberg Centret) and employee BYOD smartphones without exposing private phone numbers.
- **Alternatives considered**:
  - *Keep WhatsApp alongside a calendar-only tool*: Rejected — perpetuates split truth (`5 Why's` root cause) where swaps agreed in chat diverge from the official schedule (`Observation 1`) and GDPR phone-number exposure remains unsolved.
  - *Build an internal payroll tax/bank engine replacing `salary.dk`*: Rejected — disproportionate regulatory scope (`SKAT eIndkomst`, NemKonto, pension) outside core store scheduling problems (`SCOPE.png`).

---

## R-02: Prioritised Quality Attributes & Production Readiness (`T2 › 2`)

- **Decision**: Prioritise **(1) Security & GDPR Privacy**, **(2) Data Integrity & Legal Compliance**, and **(3) Performance & Mobile-First Usability**, while deliberately deprioritising multi-store multi-tenancy and multi-node active-active clustering.
- **Rationale**:
  1. **Security & GDPR Privacy**: Directly resolves private phone-number exposure, ex-employee access lingering (`US-01`), wage confidentiality (`US-07`), and `T2 › 9` (`401` vs. `403`, zero secrets in Git). Measurable target: `100 %` of protected endpoints enforce `401`/`403` RBAC, `0` colleague responses contain phone numbers or wage rates, and session/WS/`.ics` revocation takes `< 1 second` upon profile deactivation.
  2. **Data Integrity & Legal Compliance**: Directly prevents `Observation 1` (missed shifts), `Observation 2` (unpaid extra shifts), and statutory employer fines. Measurable target: `100 %` of schedule/swap mutations run inside ACID transactions against the server-side Danish labour-law & competency engine, with immutable override and time-approval audit logs.
  3. **Performance & Mobile-First Usability**: Floor staff check schedules and swaps on smartphones between customers, and the manager reviews month-end hours remotely. Measurable targets (`SC-001`, `SC-002`): schedule views, real-time rule checks, and chat threads respond in **`< 2.0 seconds`** (`p95 < 500 ms` locally), and `salary.dk` CSV generation completes in **`< 3.0 seconds`**.
- **Alternatives considered**:
  - *Prioritise horizontal elastic scalability / microservices first*: Rejected — a single independent store has ~5–25 employees; distributed microservices would add network failure modes and operational overhead without user value.

---

## R-03: Strict Three-Layer Backend & Dependency Rule (`T2 › 4`, Principle III)

- **Decision**: Structure the Python 3.13 / FastAPI backend into three strictly downward-pointing packages under `backend/src/bodyshift/`:
  - `presentation/` (FastAPI routers, WebSocket endpoints, Pydantic request/response DTOs, cookie/RBAC dependencies, HTTP/WS error handlers)
  - `business/` (use-case services, authoritative 9-rule Danish labour-law, competency & store engine `business/rules/`, supplement/payroll calculator, RFC 5545 `.ics` builder, quiet-mode notification orchestrator)
  - `data/` (`psycopg_pool` connection management, `UnitOfWork` transaction context, plain-Python persistence dataclasses, parameterised SQL repositories, outbound W3C Web Push HTTP gateway `webpush_gateway.py`, schema bootstrap & seed runner)
- **Rationale**:
  - Enforces strict unidirectional static and runtime dependencies: `presentation → business → data`.
  - `data/` exposes plain Python dataclasses (`UUID`, `datetime`, `date`, `time`, `Decimal`, `str`, `bool`), repository/UnitOfWork methods, and the outbound Web Push gateway without leaking `psycopg` or `pywebpush` types upward, and **never** imports from `business/` or `presentation/` (preventing circular dependencies).
  - `business/` depends only on Python stdlib, pure in-memory `cryptography`/`pwdlib` helpers, and `data/` repository & Web Push gateway contracts (injected via `UnitOfWork` factory / callable gateway so unit tests pass fast in-memory fakes with zero database or network dependency).
  - Replacing PostgreSQL requires modifying only `data/` and container configuration (`constitution.md` Principle III).
  - Verified automatically via an AST-based architectural boundary test (`backend/tests/architecture/test_layer_boundaries.py`).
- **Alternatives considered**:
  - *Two-layer / fat-router FastAPI pattern (SQL directly inside route handlers)*: Rejected — violates Principle III, couples HTTP status handling to SQL queries, and risks duplicating labour-law rules between schedule editing, swap eligibility, and acute sick coverage.
  - *Hexagonal / Clean Architecture with 5+ rings and double DTO mappers*: Rejected — unnecessary boilerplate for a single-store system compared to a clean 3-layer split with constructor-injected `UnitOfWork`.

---

## R-04: Database Selection, SSOT Persistence & Backup Strategy (`T2 › 7`, Principle V)

- **Decision**: Use **PostgreSQL 17 (`postgres:17-alpine`)** accessed via **`psycopg[binary]` 3.2+ (`psycopg_pool.ConnectionPool`)** with parameterised SQL, backed by a named Docker volume (`bodyshift_pgdata`) and documented `pg_dump` / `pg_restore` workflows.
- **Rationale**:
  - Shift schedules, swap state machines, competency join tables, read receipts, and statutory working-time records are highly relational and require **ACID transactions** and row-level locking (`SELECT ... FOR UPDATE` when approving one of several competing claims on an open shift in `US-10`/`US-11` so double-assignment is impossible).
  - Strong native types (`TIMESTAMPTZ`, `DATE`, `TIME`, `NUMERIC(10,2)` for exact DKK wages without floating-point rounding errors, `UUID`, `CHECK` constraints, and foreign keys with `ON DELETE RESTRICT` on historical shift/time records) enforce data integrity at the storage engine level as well as in `business/`.
  - Direct parameterised SQL via `psycopg 3` makes query behaviour transparent at the exam (`T2 › 7`, `T2 › 10`), eliminates ORM N+1 surprises, and guarantees SQL injection immunity.
- **Alternatives considered**:
  - *Document database (MongoDB)*: Rejected — weak fit for multi-entity relational joins (rolling 17-week hours across shifts and time entries, floor coverage overlap queries) and multi-row ACID swap approvals.
  - *SQLite file*: Rejected — single-writer file locking under concurrent WebSocket chat + HTTP requests + clock-ins, and weaker production alignment for containerised multi-process backup/restore.
  - *Vector database*: Rejected — BodyShift performs deterministic legal/scheduling queries, not semantic embedding similarity search.

---

## R-05: Authentication, RBAC (`401` vs. `403`) & AI Decision Review (`T2 › 9, 10`, Principle VII & X)

- **Decision *(AI Suggestion Modified by Team)*:** Use **stateful server-side sessions stored in PostgreSQL (`sessions` table)** delivered via **`HttpOnly`, `SameSite=Lax` cookies** (`Secure` enabled in HTTPS/production), combined with **`Argon2id` password hashing (`pwdlib[argon2]`)** and explicit two-stage FastAPI dependencies separating `401 Unauthorized` from `403 Forbidden`.
- **AI Decision Review (`T2 › 10`)**:
  - *What AI / standard FastAPI templates typically propose*: Stateless `JWT` bearer tokens stored in `localStorage` and passed via `Authorization: Bearer` headers on REST and `?token=<jwt>` query parameters on WebSockets.
  - *Why the team rejected and modified this*:
    1. `US-01` Acceptance Criterion 2 mandates **immediate access revocation** when a *Butikschef* deactivates an employee profile. Stateless JWTs remain valid until token expiry unless a server-side database check is added anyway.
    2. Storing JWTs in `localStorage` exposes credentials to XSS, and passing tokens in WebSocket URLs leaks credentials into Nginx/reverse-proxy access logs (`constitution.md` Principle IV).
  - *How the team verified the chosen design*: Verified that browser `WebSocket` handshakes on the same origin (via Nginx reverse proxy on port `8080`) automatically attach `HttpOnly`, `SameSite=Lax` cookies; verified O(1) revocation (`DELETE FROM sessions WHERE employee_id = %s` + closing active in-memory WebSockets + nulling `calendar_token`); and specified dedicated automated tests for the `401` vs. `403` matrix and immediate deactivation revocation.
- **Strict `401` vs. `403` Separation**:
  - `get_current_user` dependency checks cookie presence, session existence/expiry in PostgreSQL, and `employee.is_active == True`. Failure raises `401 Unauthorized` (and clears stale cookie). Users with `must_change_password == True` are restricted (`403 Forbidden` with code `PASSWORD_CHANGE_REQUIRED`) from all store endpoints except `/api/v1/auth/me`, `/api/v1/auth/change-password`, and `/api/v1/auth/logout`.
  - `require_manager` / resource-ownership checks run *after* `get_current_user` succeeds; a `Butiksmedarbejder` calling manager routes or another employee's private time/wage resource receives `403 Forbidden`.

---

## R-06: REST API Versioning & OpenAPI 3.0 Contract Sync (`T2 › 6`, Principle IV)

- **Decision**: Prefix all REST endpoints with `/api/v1/`, pin FastAPI's schema generator to **OpenAPI `3.0.3`**, commit the canonical contract at `specs/001-bodyshift-mvp/contracts/openapi.yaml`, mount it into a dedicated `swaggerapi/swagger-ui` container in `docker-compose.yml`, and enforce zero drift via an automated contract test (`backend/tests/contract/test_openapi_sync.py`).
- **Rationale**:
  - Explicit URL-prefix versioning (`/api/v1/...`) makes breaking vs. non-breaking API evolution concrete (`T2 › 6`): additive optional fields or new endpoints stay in `v1`, whereas breaking payload/status/removal changes introduce `/api/v2/...` routers alongside `/api/v1/...` during a deprecation window while reusing the exact same `business/` services underneath.
  - Automated schema comparison between `app.openapi()` and `specs/001-bodyshift-mvp/contracts/openapi.yaml` guarantees documentation and code can never silently diverge.
- **Alternatives considered**:
  - *Header-based versioning (`Accept: application/vnd.bodyshift.v1+json`)*: Rejected — harder to inspect in browser DevTools, Nginx logs, and Swagger UI interactive testing.
  - *Unverified hand-written OpenAPI YAML*: Rejected — prone to drift during implementation (`Principle IV`).

---

## R-07: Real-Time Chat, Web Push (`OQ-4`) & Smartphone HTTPS Strategy (`T2 › 5, 8, 9`, Principle IV & VIII)

- **Decision**:
  1. **In-app real-time**: Single multiplexed WebSocket endpoint `/ws` (proxied by Nginx at `ws://localhost:8080/ws` or `wss://<host>/ws`), authenticated via the `HttpOnly` session cookie during handshake, pushing typed JSON events (`chat.message`, `notification.created`, `schedule.published`, `shift.updated`, `swap.updated`, `announcement.published`, `session.revoked`).
  2. **OS pop-up notifications when app is closed (`OQ-4`, `US-16`)**: W3C Web Push API (`pywebpush` with VAPID ECDSA P-256 keys) + PWA Service Worker (`sw.js`). Server-side notification dispatch enforces user preferences (`mute_group_chat`, `quiet_on_days_off` checked against whether the recipient has a non-sick shift on the current `Europe/Copenhagen` date, while opted-in critical shift alerts bypass chat mute).
  3. **Local `localhost` vs. Smartphone HTTPS Demo (`OQ-4`)**:
     - On a developer laptop (`docker compose up`), `http://localhost:8080` is a W3C **Secure Context**, so PWA installation, Service Worker registration, and Web Push pop-ups work natively without TLS setup.
     - For live smartphone demonstration over Wi-Fi/cellular, browsers require an HTTPS origin with a trusted certificate. Because Nginx serves both the PWA and `/api` + `/ws` on single port `8080`, running a zero-config HTTPS tunnel (`cloudflared tunnel --url http://localhost:8080`) immediately provides a valid `https://*.trycloudflare.com` origin supporting smartphone Home Screen PWA install, `wss://` WebSockets, and native iOS (16.4+) / Android Web Push pop-ups.
  4. **VAPID Key Provisioning Without Committing Secrets (`OQ-4`, `T2 › 9`)**:
     - `.env.example` leaves `VAPID_PUBLIC_KEY` and `VAPID_PRIVATE_KEY` blank.
     - On startup, if env vars are unset (fresh `git clone` + `docker compose up`), the backend generates a local dev ECDSA P-256 VAPID keypair and stores it in PostgreSQL (`store_settings` table inside `bodyshift_pgdata`), exposing only the public key via `GET /api/v1/notifications/vapid-public-key`. In production, keys are injected via `.env` / secret manager and never stored in Git.
- **Alternatives considered**:
  - *HTTP short-polling every 3 seconds*: Rejected — wastes mobile battery, adds latency to shift chat, and fails Principle IV.
  - *Firebase Cloud Messaging (FCM) SDK*: Rejected — requires Google Cloud credentials that break offline/fresh-clone `docker compose up`.
  - *Self-signed TLS certificate in Nginx by default*: Rejected — triggers browser security warnings and Service Worker registration failures on smartphones unless a root CA is manually installed on every test phone.

---

## R-08: External System Boundaries — RFC 5545 `.ics` & `salary.dk` CSV (`T2 › 5`, Principle IV)

- **Decision**:
  1. **Private Calendar Sync (`US-07`)**: `GET /api/v1/calendar/{calendar_token}.ics` serves an RFC 5545 `VCALENDAR` (`PRODID:-//BodyShift//The Body Shop//DA`, `X-WR-CALNAME:BodyShift Vagter`, `VTIMEZONE` / `Europe/Copenhagen`). Each shift emits a stable `UID` (`shift-{shift_id}@bodyshift.local`) and monotonically increasing `SEQUENCE` (`shift.version`). If a published shift is reassigned away from an employee via swap or cancelled, that employee's feed emits a `STATUS:CANCELLED` tombstone `VEVENT` (with incremented `SEQUENCE`) for 30 days so Apple/Google Calendar removes the shift cleanly (`SC-004`). Employees can rotate their 256-bit `calendar_token` anytime, and profile deactivation sets `calendar_token = NULL` (returning `404`/`410` immediately).
  2. **Payroll Export (`US-19`)**: `GET /api/v1/payroll/export?period=YYYY-MM` verifies zero open clock-ins and zero `REGISTRERET`/`AFVENTER_GODKENDELSE`/`AFVIST_RETUR` time entries exist in `YYYY-MM` (returning `409 Conflict` with the blocking list if any remain), then streams a UTF-8 with BOM (`\xef\xbb\xbf`) CSV using `;` delimiter and `,` decimal separator with exact Danish headers (`FR-032`) and logs an immutable `payroll_exports` audit record.
- **Alternatives considered**:
  - *Google Calendar & Apple iCloud OAuth2 write APIs*: Rejected — Apple CalDAV has no simple consumer OAuth2 flow, and Google OAuth2 requires external client secrets and domain verification incompatible with local `docker compose up`.
  - *Direct `salary.dk` REST webhook push*: Rejected — out of scope (`spec.md › Out-of-Scope Boundaries`, `SCOPE.png`) and couples BodyShift to external third-party API credentials instead of the store's actual bookkeeper CSV review workflow (`TM3` Fase 3).

---

## R-09: Deterministic Danish Labour-Law, Public Holiday & Supplement Algorithms (`OQ-1`–`OQ-3`, Principle VI)

- **Decision**: Implement all date/time and rule calculations in pure Python inside `backend/src/bodyshift/business/rules/` anchored to `ZoneInfo("Europe/Copenhagen")`:
  1. **Danish Public Holidays & Special Retail Days**: Computed algorithmically via the anonymous Gregorian (Meeus/Jones/Butcher) Easter formula for any year covering the 10 statutory Danish public holidays (*Nytårsdag*, *Skærtorsdag*, *Langfredag*, *Påskedag*, *2. Påskedag*, *Kristi Himmelfartsdag*, *Pinsedag*, *2. Pinsedag*, *1. Juledag*, *2. Juledag* — excluding *Store Bededag* abolished from 2024) plus *Grundlovsdag* (5 Jun) and *Juleaftensdag* (24 Dec) as closed holidays (`closed_on_public_holidays = TRUE`, earning Sunday/holiday supplement if worked). *Nytårsaftensdag* (31 Dec) has fixed store opening hours `10:00–14:00` and also earns the `+58 kr./t` Sunday/holiday supplement.
  2. **7 Statutory & Competency Rules (`FR-011`)**:
     - `REST_11H`: Minimum `660 minutes` (`11h00m`) between `prev.ends_at` and `next.starts_at`.
     - `WEEKLY_DAY_OFF`: At most `6` consecutive `Europe/Copenhagen` calendar dates with ≥1 worked/scheduled shift (`≥1` day off in every 7-day sliding window).
     - `MAX_48H_AVG`: Sliding 17-week (`119-day`) window checking `sum(net_hours) / 17 <= 48.0` across all 17-week windows overlapping the candidate shift (always dividing by `17` even for new hires with `< 17` weeks of history; crediting `GODKENDT` `FERIEOENSKE` at prorated `contract_weekly_hours`; keeping `is_sick_reported` shifts' scheduled net hours in the 17-week sum; and evaluating calendar days in `Europe/Copenhagen` with actual elapsed net hours across 23h/25h DST transitions). To prevent double-counting, any past shift with a closed linked `time_entry` (`shift_id = shift.id`) uses the `time_entry` net hours instead of the planned `shift` hours, while unscheduled `time_entries` (`shift_id IS NULL`) and unclocked/future `shifts` contribute their own net hours.
     - `MANDATORY_BREAK_6H`: Any shift with gross duration `(ends_at - starts_at) >= 360 minutes` requires `break_minutes >= 30` (a single contiguous unpaid break).
     - `SHIFT_CONFLICT`: Zero overlap with another active shift of the same employee (double-booking is **strictly non-overridable**, `can_override = FALSE`), registered unavailability (`UTILGAENGELIGHED` with `status = 'REGISTRERET'`, `BLOCKING` / `can_override = TRUE`), approved vacation (`FERIEOENSKE` with `status = 'GODKENDT'`, `BLOCKING` / `can_override = TRUE`), or registered sick leave (`BLOCKING` / `can_override = TRUE`); pending vacation wishes (`FERIEOENSKE` with `status = 'AFVENTER'`) emit a non-blocking advisory `WARNING`. Emergency overrides or published-shift time edits with `< 4 weeks` notice (`< 28 days`) create a `shift_change_confirmations` row (`AFVENTER_MEDARBEJDER`) allowing the assigned employee to **Accepter** (`ACCEPTERET`) or **Afvis** (`AFVIST`, which unassigns an overridden shift or reverts a short-notice time edit and urgently notifies *Butikschef*).
     - `KEYHOLDER_COVERAGE`: Every open day's `[open_time, open_time + 30m]` and `[close_time - 30m, close_time]` interval must have unbroken continuous coverage (zero uncovered minutes) by ≥1 assigned, non-sick shift of an employee with `AABNE_LUKKEANSVARLIG` (different keyholders may cover opening vs. closing; skipped on closed weekdays or Danish public holidays with `closed_on_public_holidays = TRUE`); additionally, any shift with `shift_type.code = 'VAREOPFYLDNING'` requires an assigned employee holding `AABNE_LUKKEANSVARLIG`. During incremental `KLADDE` shift creation, incomplete day-level opening/closing coverage emits a non-blocking `WARNING` (preventing a bootstrap save deadlock when adding the first shift of a day) and becomes a hard `BLOCKING` `409 Conflict` on `POST /schedules/{id}/publish`, on published-shift edits/deletions, and on shift swaps/claims.
     - `NYANSAT_SUPERVISION`: Every time slice of a shift assigned to an employee holding `NYANSAT` (without `ERFAREN`/`AABNE_LUKKEANSVARLIG`, which supersede `NYANSAT`) must overlap ≥1 assigned, non-sick shift `[starts_at, ends_at]` of a colleague holding `ERFAREN` or `AABNE_LUKKEANSVARLIG` (unpaid breaks on the supervising colleague's shift do not interrupt supervision coverage).
  3. **Supplement Slicing (`FR-031`, `FR-032`)**: Gross worked minutes are first partitioned into four mutually exclusive `Europe/Copenhagen` buckets (`Normaltimer`, `Aftentimer` Mon–Fri 18:00–24:00, `Lørdagstimer` Sat 15:00–24:00, `Søn- og helligdagstimer` Sun & public holidays 00:00–24:00, with Sunday/holiday precedence). Unpaid `break_minutes` are then deducted from `Normaltimer` first, and only any remaining break minutes exceeding `Normaltimer` are deducted from supplement windows (lowest supplement rate first). `Bruttoløn = (TotalNetHours * Timeløn) + (Aftentimer * rate_evening + Lørdagstimer * rate_saturday + SønHelligdagstimer * rate_sunday_holiday)`, using `Decimal` (`ROUND_HALF_UP` to 2 decimals).
- **Alternatives considered**:
  - *Third-party holiday HTTP API*: Rejected — introduces external network failure risk and breaks sandboxed/offline execution.
  - *SQL stored procedures for rule checks*: Rejected — splits business logic across Python and PL/pgSQL, violating Principle III and slowing unit testing.

---

## R-10: Production Hosting Recommendation & Biggest Architectural Weakness (`T2 › 8, 10`, Principle X)

- **Production Hosting Decision (`T2 › 8`)**: Deploy in **European Cloud (EU/EEA managed VM or container host, e.g., Hetzner Cloud Finland/Germany or Azure Denmark East)** behind TLS 1.3 rather than on-premises in Frederiksberg Centret.
  - *Rationale*: Owner-manager Anna Jacobsen operates from the Faroe Islands while employees access schedules from home on smartphones. On-prem store hardware in a shopping centre backroom lacks redundant power/ISP, requires physical IT maintenance, and would isolate remote management during store network outages. EU/EEA cloud hosting keeps personal data inside GDPR jurisdiction, enables automated off-site encrypted `pg_dump` backups, and costs minimal monthly overhead for a single store.
- **Biggest Remaining Architectural Weakness (`T2 › 10`)**:
  - **Single-process in-memory WebSocket state (`ConnectionManager`) & external `.ics` polling lag**:
    1. Active WebSocket connections are held in memory inside a single FastAPI/Uvicorn worker process. If BodyShift needed to scale horizontally across multiple backend container instances for high availability or multi-store growth, WebSocket broadcasts (`chat.message`, `swap.updated`, immediate session-revocation close frames) triggered on Instance A would not reach clients connected to Instance B without introducing a shared pub/sub bus (such as PostgreSQL `LISTEN/NOTIFY` or Redis Pub/Sub). Within MVP's single-store scope (~5–25 users), a single async worker handles the load comfortably without broker complexity.
    2. Secondarily, RFC 5545 `.ics` calendar sync is pull-based: Google Calendar refreshes external `.ics` subscriptions only every ~12–24 hours, so urgent same-day schedule or sick-shift updates must rely on BodyShift's W3C Web Push / in-app notifications rather than instant calendar propagation.
