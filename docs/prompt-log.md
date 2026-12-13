# BodyShift Prompt Log & AI Decision Review

**Purpose**: Curated record of key prompts, prompt intent, Gemini 4 model selection, human review outcomes, and AI-proposed architecture decisions evaluated by the team across the Spec Kit lifecycle (`Constitution → Specify → Clarify → Plan → Tasks → Implement → Converge`).  
**Sources**: `constitution.md` (Principle X, Deliverable `D9`), `T1` (*Metodeafsnit; Softwarearkitektur og IT-infrastruktur*), `T2 › 10` (*AI, prompts og ejerskab*).

---

## 1. Model Selection Policy (`constitution.md` Principle X)

| Model Tier | Intended Use in BodyShift |
|---|---|
| **Gemini 4 Carbon** | Project constitution, system architecture & planning (`/speckit-plan`), complex rule-engine debugging, and final `/speckit-converge` audit |
| **Gemini 4 Neon** | Feature specification (`/speckit-specify`), clarification (`/speckit-clarify`), task breakdown (`/speckit-tasks`), core business rules, and RBAC/security implementation |
| **Gemini 4 Hydrogen** | Routine CRUD endpoints, standard UI components, seed data, and documentation updates |

---

## 2. Curated Key Prompts Across Spec Kit Phases

### `P-01` — Project Constitution Ratification
- **Date**: 2026-11-30
- **Spec Kit Phase**: `/speckit-constitution`
- **Model**: Gemini 4 Carbon
- **Intent**: Establish binding technical, architectural, security, and workflow governance (`constitution.md` v1.0.0) aligned with both teacher exam briefs (`T1`, `T2`) and the store case (`TM1`–`TM3`), ensuring all 19 Danish user stories are planned in one unified MVP specification and delivered in MoSCoW waves.
- **Key Prompt Summary**: Instructed the agent to synthesise teacher requirements (`3-layer backend`, `REST/OpenAPI 3.0`, `PostgreSQL SSOT`, `401 vs. 403`, `Docker Compose`, `production readiness`) with team decisions (`Python 3.13 + FastAPI`, `React/TS/Tailwind PWA`, `WebSockets + W3C Web Push`, `.ics` calendar sync, `salary.dk` CSV export, Danish UI/user stories vs. English engineering artefacts).
- **Human Review & Outcome**: Verified every principle cites its authoritative source (`T1`–`T3`, `TM1`–`TM3`, `TD`) and added 5 explicit open questions (`OQ-1`–`OQ-5`) so domain edge cases could not be guessed silently during coding. Committed to `main`.

### `P-02` — Unified MVP Specification (`US-01`–`US-19`)
- **Date**: 2026-11-30
- **Spec Kit Phase**: `/speckit-specify`
- **Model**: Gemini 4 Neon
- **Intent**: Translate the team's 5 epics and 19 Danish user stories (`context/team/User Story.md`) into a technology-agnostic, testable `specs/001-bodyshift-mvp/spec.md` with Given/When/Then acceptance criteria, functional requirements (`FR-001`–`FR-032`), edge cases, and measurable success criteria (`SC-001`–`SC-008`).
- **Key Prompt Summary**: Directed the agent to preserve exact `US-01`–`US-19` identifiers and Danish user-story wording while keeping engineering prose in English, avoiding premature implementation details, and documenting `OQ-1`–`OQ-3` assumptions for clarification.
- **Human Review & Outcome**: Cross-checked via `specs/001-bodyshift-mvp/checklists/requirements.md` (16/16 checks passed) to verify 100 % VPC and BPMN traceability and confirm zero phone-number leakage or out-of-scope multi-store creep.

### `P-03` — Domain & Legal Edge-Case Clarification (`OQ-1`–`OQ-3`)
- **Date**: 2026-11-30
- **Spec Kit Phase**: `/speckit-clarify`
- **Model**: Gemini 4 Neon
- **Intent**: Eliminate every operational and statutory ambiguity before architectural design so the labour-law engine, swap timeouts, time tracking, and `salary.dk` CSV export are 100 % deterministic.
- **Key Prompt Summary**: Answered targeted clarification questions resolving:
  1. `OQ-1`: Rolling 17-week net-hours 48h average, 30-min unpaid break on shifts strictly `> 6h`, and 30-min opening/closing *Åbne-/lukkeansvarlig* windows.
  2. `OQ-2`: Configurable store hours (seeded Mon–Fri `10:00–19:00`, Sat–Sun `10:00–16:30`, Danish public holidays closed), 4 shift types, post-deadline manager override for unavailability, and swap auto-expiry (`24h` after creation or `2h` before shift start).
  3. `OQ-3`: UTF-8 BOM semicolon CSV with Danish decimal commas and seeded retail supplement rates (`+29` / `+52` / `+58 kr./t`).
  4. `FR-032`: Auto-approve clocked shifts matching plan within `±5 minutes`; hard-block payroll export if any open clock-ins or `Afventer godkendelse` entries remain.
  5. `FR-001`: One-time temporary password shown once to *Butikschef* on account creation/reset (removing external SMTP server dependency).
- **Human Review & Outcome**: Confirmed all five decisions directly match Danish retail norms and the store's real monthly `salary.dk` workflow; recorded under `spec.md › Clarifications`.

### `P-04` — Architecture, Data Model & API Contracts (`/speckit-plan`)
- **Date**: 2026-11-30
- **Spec Kit Phase**: `/speckit-plan`
- **Model**: Gemini 4 Carbon
- **Intent**: Produce the full implementation plan (`plan.md`), technical research (`research.md`), PostgreSQL 17 schema (`data-model.md`), canonical OpenAPI 3.0.3 contract (`contracts/openapi.yaml`), real-time/external contracts, and validation guide (`quickstart.md`), while resolving `OQ-4` (Web Push HTTPS demo & VAPID lifecycle) and `OQ-5` (current store architecture baseline for *The Body Shop – Frederiksberg Centret*).
- **Key Prompt Summary**: Invoked `/speckit-plan` against `spec.md` and `constitution.md`, followed by a human-requested refinement splitting Wave 1 (`16 Must Have` stories) into three incremental sub-waves (`Wave 1A`, `Wave 1B`, `Wave 1C`) for parallel team work and earlier runnable milestones.
- **Human Review & Outcome**:
  - Verified all 10 Constitution Check gates pass pre-research and post-design (`0` violations).
  - Verified strict downward-only 3-layer imports (`presentation → business → data`) backed by an AST boundary test (`test_layer_boundaries.py`).
  - Split Wave 1 into `1A` (`US-01`–`US-07`), `1B` (`US-10`–`US-16`), and `1C` (`US-18`–`US-19` + security/contract audit) so the paper schedule is replaced first, WhatsApp second, and manual `salary.dk` tallying third.

### `P-05` — Dependency-Ordered Task Breakdown (`/speckit-tasks`)
- **Date**: 2026-11-30
- **Spec Kit Phase**: `/speckit-tasks`
- **Model**: Gemini 4 Neon
- **Intent**: Generate an actionable, dependency-ordered `specs/001-bodyshift-mvp/tasks.md` (`T001`–`T140`) grouped by user story and MoSCoW wave (`Wave 1A`, `Wave 1B`, `Wave 1C`, `Wave 2`, `Wave 3`) with explicit `[P]` parallel markers and per-story test gates.
- **Key Prompt Summary**: Invoked `/speckit-tasks` against `spec.md`, `plan.md`, `data-model.md`, and `contracts/openapi.yaml` to map every functional requirement (`FR-001`–`FR-032`) to concrete backend, frontend, contract, and security tasks.
- **Human Review & Outcome**: Verified full traceability across all 19 user stories (`US-01`–`US-19`), mandatory Wave 1C OpenAPI/RBAC release gates (`T134`–`T135`), and exam deliverables (`T136`–`T140`).

### `P-06` — Pre-Implementation Requirements & Compliance Review (`CHK001`–`CHK038`)
- **Date**: 2026-11-30 – 2026-12-01
- **Spec Kit Phase**: `/speckit-checklist` + Interactive Team Review (`pre-implement.md`)
- **Model**: Gemini 4 Hydrogen (Medium / High)
- **Intent**: Stress-test all requirements across `spec.md`, `data-model.md`, `research.md`, `contracts/openapi.yaml`, and `tasks.md` against Danish labour-law edge cases, payroll rules, UX/accessibility, GDPR, and operational resilience before running `/speckit-analyze` and `/speckit-implement`.
- **Key Prompt Summary**: Walked interactively through all 38 checklist items (`CHK001`–`CHK038`) in `specs/001-bodyshift-mvp/checklists/pre-implement.md`, resolving domain ambiguities and updating the specification and downstream design artefacts after each team decision.
- **Human Review & Outcome**: Closed all `38/38` checklist items (`[x]`) with explicit team-confirmed rules:
  - **48h / 17-week average (`FR-011`)**: Fixed 17-week divisor for new hires; paid vacation (contracted hours) and sick leave (scheduled hours) count toward the 48h ceiling without lowering the average; `Europe/Copenhagen` calendar-day evaluation across DST transitions.
  - **Mandatory break & supplement deduction (`FR-011`, `FR-031`)**: Changed from `> 6h` to `>= 6h` gross duration (`30` min contiguous unpaid break); deducted from `Normaltimer` first rather than shift midpoint; `0 <= break_minutes < clocked gross` and automatic `0`-reset when planned `>= 6h` shifts clock out `< 6h`.
  - **Keyholder, *Vareopfyldning* & Danish retail holidays (`FR-010`, `FR-011`)**: Unbroken 30-min open/close keyholder coverage (allowing separate opener/closer); *Vareopfyldning* always requires *Åbne-/lukkeansvarlig*; *Grundlovsdag* (5 Jun) and *Juleaftensdag* (24 Dec) closed by default; *Nytårsaftensdag* (31 Dec) open `10:00–14:00` with `+58 kr./t` holiday supplement.
  - **Overrides, swaps, sick leave & payroll (`FR-012`, `FR-017`, `FR-022`, `FR-025`, `FR-032`)**: Double-booking strictly non-overridable; pending vacation wishes emit advisory warnings; acute sick reports require confirmation modal + manager approval with a 15-min reversal window; announcements use explicit *"Markér som læst"*; `payroll_exports` stores an immutable `csv_content` snapshot.

### `P-07` — Phase 1 Setup: 3-Layer Skeleton, PWA Config & 4-Service Docker Compose (`T001`–`T008`)
- **Date**: 2026-12-01
- **Spec Kit Phase**: `/speckit-implement T001-T008` + Critical Review Remediation
- **Model**: Gemini 4 Neon (High)
- **Intent**: Scaffold the strict three-layer Python 3.13 / FastAPI directory layout (`presentation`, `business`, `data`), React + TypeScript + Vite + Tailwind Danish PWA configuration (`manifest.webmanifest`, `sw.js`, `nginx.conf`, PNG icons), secrets hygiene templates (`.gitignore`, `.env.example`, `.dockerignore`), and the 4-service `docker-compose.yml` topology (`db`, `backend`, `frontend`, `swagger-ui`) on `bodyshift_internal`.
- **Key Prompt Summary**: Executed the Phase 1 Setup batch (`T001`–`T008`) against `plan.md`, `constitution.md` (v1.3.0), and `contracts/realtime-and-external-interfaces.md`, followed by a human-triggered critical code review and remediation pass hardening Service Worker same-origin navigation, raster PNG PWA icons, `tsconfig.json` config coverage, `DATABASE_URL` credential derivation in Compose, non-root `backend` container execution, and upstream `X-Forwarded-Proto` preservation in Nginx.
- **Human Review & Outcome**: Verified `npm run typecheck`, `npm run build`, `sw.js` same-origin URL guard checks, `docker compose config` (default + overridden `POSTGRES_PASSWORD`), `nginx -t`, non-root container user check, and full `docker compose build` (`backend` Python 3.13 + `frontend` Node 22 → Nginx 1.27). Committed to `main` (`1e8da4c`).

### `P-08` — Phase 2 Foundational (Part 1): Config, 31-Table PostgreSQL 17 Schema, UoW & Core Repositories (`T009`–`T014`)
- **Date**: 2026-12-01
- **Spec Kit Phase**: `/speckit-implement T009-T014`
- **Model**: Gemini 4 Neon (High)
- **Intent**: Implement the environment settings loader (`config.py`), idempotent 31-table PostgreSQL 17 DDL (`001_schema.sql`), `psycopg_pool` connection management + `UnitOfWork` transaction lifecycle + plain-Python persistence dataclasses (`db.py`, `uow.py`, `records.py`), pure domain exceptions (`business/exceptions.py`), and core repositories (`session_repo.py`, `store_settings_repo.py`, `notification_repo.py`).
- **Key Prompt Summary**: Implemented `T009`–`T014` strictly enforcing downward-only layer dependencies, zero hardcoded credentials, GDPR exclusion of private phone columns from `employees`, and transactional safety (including blocking stale repository access after `UnitOfWork.__exit__`).
- **Human Review & Outcome**: Verified with 55 automated unit and live PostgreSQL 17 regression tests (`backend/tests/unit/test_batch2_foundation.py`) using rolled-back transactions without mutating dev data. Committed to `main` (`5238655`).

### `P-09` — Phase 2 Foundational (Part 2): Core Services, RBAC, WebSocket Gateway, FastAPI Bootstrap & Seed Runner (`T015`–`T019`)
- **Date**: 2026-12-01
- **Spec Kit Phase**: `/speckit-implement T015-T019` + Adversarial Critical Review & Remediation
- **Model**: Gemini 4 Neon (High)
- **Intent**: Build the Layer-2 core services (`HealthService`, `StoreSettingsService`, `NotificationService`, `SessionService`), Danish exception-to-HTTP mapper + shared DTOs + two-stage RBAC (`401` / `403 PASSWORD_CHANGE_REQUIRED` / `403 FORBIDDEN_ROLE`), cookie-authenticated `/ws` gateway (`ConnectionManager` + `4401`/`4403` close codes), FastAPI composition root (`main.py`) with genuine OpenAPI 3.0.3 output, and the idempotent Frederiksberg Centret store seed runner (`seed.py`).
- **Key Prompt Summary**: Executed `/speckit-implement T015-T019`, then ran a strict read-only adversarial code review against live PostgreSQL 17, followed by a dedicated remediation prompt fixing every must-fix defect before acceptance.
- **Human Review & Outcome**: Adversarial review caught and fixed seven concrete defect areas that initial passing tests had missed: (1) expired session `DELETE` rolling back inside `UnitOfWork` before `UnauthorizedError`, (2) partial/malformed VAPID env validation & concurrency-safe `save_vapid_keys_if_missing`, (3) numeric overflow `500`s / explicit `null` handling on `StoreSettingsUpdate` / safe Danish `500` fallback handler, (4) WebSocket CSWSH `Origin` validation (trusting only `Host` + private-proxy `X-Forwarded-Proto`), rejecting all `/ws` query parameters, binary-frame `1003` handling, and post-registration revocation re-checks, (5) genuine OpenAPI `3.0.3` conversion (`nullable: true`, singular `example`, `cookieAuth`, `servers`), (6) holiday/date-boundary seed fixes, preserving manager-deleted `checklist_templates`, and cleanly disabling demo seeding when `SEED_DEV_PASSWORD` is empty, and (7) replacing destructive `TRUNCATE` in `test_batch3_foundation.py` with isolated temporary PostgreSQL schemas.

### `P-10` — Phase 2 Foundational (Part 3): AST 3-Layer Verifier, Shared `pytest` Fixtures & Frontend Foundation (`T020`–`T021`)
- **Date**: 2026-12-01
- **Spec Kit Phase**: `/speckit-implement T020-T021` + Critical AI Code Review & Remediation
- **Model**: Gemini 4 Neon (High)
- **Intent**: Complete Phase 2 by adding the AST 3-layer architecture boundary verifier (`test_layer_boundaries.py`), isolated PostgreSQL schema + ASGI `httpx.AsyncClient` / cookie login `pytest` fixtures (`conftest.py`), and the typed cookie-based frontend `/api/v1` client, same-origin `/ws` hook, `AuthContext`, `NotificationContext`, Danish `ConnectionBanner`, and responsive mobile/desktop `AppShell` (`App.tsx`).
- **Key Prompt Summary**: Executed `/speckit-implement T020-T021`, followed by a read-only critical code review prompt auditing all deliverables against `spec.md`, `plan.md`, `constitution.md`, `data-model.md`, and `contracts/openapi.yaml`, and a focused remediation pass fixing all 10 must-fix findings plus safe in-scope hardening.
- **Human Review & Outcome**: Verified with AST boundary tests (`test_layer_boundaries.py`), isolated schema fixtures (`conftest.py`), and 15 frontend unit tests (`frontend/tests/foundation.test.mjs`). The AI critical review identified and remediated ten concrete defects before acceptance: (1) nested duplicate FastAPI lifespans across `async_client`/`manager_client`/`employee_client` fixed via a single shared `started_app` fixture, (2) fail-safe PostgreSQL schema & pool cleanup on partial setup failure + `options=` URL merging, (3) AST false negatives on `importlib.import_module(name=..., package=...)` + `pydantic`/`uvicorn` bans in `business`, (4) `StoreOpeningHour` non-nullable OpenAPI parity in `types.ts`, (5) `buildUrl` query merging, stopping `4xx` responses from clearing `503` DB outages, and monotonic concurrent request ordering in `client.ts`, (6) generation- and user-scoped `AuthSessionStore` / `NotificationStore` / `createWebSocketController` with logout & user-switch wipe of private toasts/timers, stale in-flight request cancellation, immediate `4403` enforcement, and `ping`/`pong` timeout, (7) keyboard accessibility (`Escape`, click-outside, drawer Tab focus trap & focus restoration, non-colour-only toast indicators, `44px` touch targets, exact route matching), (8) replacing premature inline `T031` login/password forms in `App.tsx` with clearly labelled Danish foundation placeholders, (9) adding this `P-10` log entry, and (10) adding committed automated frontend regression tests (`frontend/tests/foundation.test.mjs`). Committed to `main` (`f40d6dd`).

### `P-11` — Wave 1A: Access Control, Draft Planning, 7-Rule Labour-Law Engine & `.ics` Sync (`T022`–`T066`)
- **Date**: 2026-12-01 – 2026-12-02
- **Spec Kit Phase**: `/speckit-implement` Batches 5–12 (`US-01`–`US-07`)
- **Model**: Gemini 4 Neon (High)
- **Intent**: Deliver the complete Wave 1A vertical slice replacing the backroom paper calendar: employee lifecycle & instant offboarding (`US-01`/`US-02`), unavailability deadlines (`US-03`), draft planner with Danish holidays and 3 staffing-gap types (`US-04`), authoritative 7-rule labour-law & competency engine with logged emergency override (`US-05`), SSOT publishing with `< 4 week` confirmations (`US-06`), and mobile *"Min vagtplan"*, GDPR-safe *"Teamoversigt"*, and RFC 5545 `.ics` subscription feed (`US-07`).
- **Human Review & Outcome**: Each batch was verified via unit boundary tests (`tests/unit/rules/`), `.ics` exporter tests (`tests/unit/exporters/`), and live PostgreSQL integration tests before committing (`5af944f`, `ec29ac3`, `94ed367`, `e37b862`, `cb5dc6e`).

### `P-12` — Wave 1B: Pre-Validated Swaps, Acute Sickness, Contextual Shift Chat & Quiet-Mode Web Push (`T067`–`T104`)
- **Date**: 2026-12-02
- **Spec Kit Phase**: `/speckit-implement` Batches 13–19 (`US-10`–`US-16`)
- **Model**: Gemini 4 Neon (High)
- **Intent**: Retire the private WhatsApp group by delivering pre-validated 1-to-1 swaps, handovers & *Ledige vagter* (`US-10`), 1-click manager approval with atomic `.ics` tombstones (`US-11`), acute sickness reporting with 15-min undo (`US-12`) and 1-click *"Ledig grundet Sygdom"* release (`US-13`), contextual shift chat with inline *"Overtag"* (`US-14`), operations announcement board with explicit read receipts (`US-15`), and real-time 1-to-1/group WebSocket chat + W3C Web Push (VAPID) with user-controlled day-off quiet mode (`US-16`).
- **Human Review & Outcome**: Verified every workflow via integration & WebSocket tests (`tests/integration/test_swaps_sick_leave.py`, `test_chat_announcements_push.py`) and manual browser checks before committing (`0eea15e`, `7a6efbc`, `4568b0d`, `18cd20c`, `8d4befa`, `e496626`, `0f90fb3`).

### `P-13` — Wave 1C & MVP Security/OpenAPI Gates: Time Tracking, `salary.dk` CSV & Full Audit (`T105`–`T117`, `T134`–`T135`)
- **Date**: 2026-12-02
- **Spec Kit Phase**: `/speckit-implement` Batches 20–22 (`US-18`–`US-19`, MVP Release Gate)
- **Model**: Gemini 4 Neon (High)
- **Intent**: Deliver statutory clock-in/out (`±5 min` auto-approval, single open clock-in lock), deviation requests (`US-18`), manager time control with minute-by-minute Copenhagen supplement math (`+29`/`+52`/`+58 kr./t`), hard-blocked `salary.dk` UTF-8 BOM CSV export with frozen `payroll_exports` snapshots (`US-19`), OpenAPI `3.0.3` contract parity (`T134`), and the full `401`/`403`/GDPR/revocation/`503` security suite (`T135`).
- **Human Review & Outcome**: `T134` immediately caught and resolved two subtle OpenAPI schema mismatches (`ComplianceConflictError` default fields and an undocumented optional field on `TimeEntryDetailWithSupplements`), achieving 100 % field and required parity across 70+ schemas. Committed (`fb0babe`, `f2682ee`).

### `P-14` — Wave 2 & Wave 3: Templates, Live Budget, Consolidated Absence Calendar & Shift Checklists (`T118`–`T133`)
- **Date**: 2026-12-02
- **Spec Kit Phase**: `/speckit-implement` Batches 23–25 (`US-08`, `US-09`, `US-17`)
- **Model**: Gemini 4 Neon (High)
- **Intent**: Deliver reusable 1/2/4-week shift templates (`merge`/`replace`) and live norm-hour/wage-cost tracking (`US-08`), the consolidated *Fraværskalender* highlighting keyholder overlaps with `409 VACATION_SHIFT_CONFLICT` shift-unassignment confirmation (`US-09`), and shift-type checklists + cross-day handover notes skipping closed weekdays & Danish holidays (`US-17`).
- **Human Review & Outcome**: Replaced the last frontend placeholder page, promoted all remaining Wave 2 & Wave 3 operations out of `DEFERRED_WAVE2_WAVE3_OPERATIONS` (reaching 100 % live OpenAPI `3.0.3` contract coverage), and verified `220/220` backend tests + `15/15` frontend tests green. Committed (`b2e5e03`, `0ff76e1`).

### `P-15` — Phase 22 Polish, 19 Team UI Design Principles, Full E2E & Converge Audit (`T136`–`T140`)
- **Date**: 2026-12-02
- **Spec Kit Phase**: `/speckit-implement T136-T140` + `/speckit-converge`
- **Model**: Gemini 4 Neon (High)
- **Intent**: Produce final exam deliverables (`README.md`, `CONTRIBUTE.md`, updated `docs/prompt-log.md`, `docs/converge-report.md`), systematically apply the team's 19 curated UI design principles (`context/team/ui-designprincipper/designprincipper.md`) + WCAG 2.1 AA / Modern Web Guidance across `frontend/src/`, and execute full `quickstart.md` E2E verification (`docker compose down/up` persistence, `pg_dump`/`pg_restore`, and live `503` DB outage recovery).
- **Key Prompt Summary**: Explicitly instructed the agent to weave all 19 team-authored UI principles (OKLCH tokens, tabular numbers, kerning/leading, `safe-area` insets, `>= 44×44 px` touch targets & bigger hit areas, IME-safe `Enter` to submit, origin-aware `< 300ms` interruptible transitions, staging of focus, Gestalt grouping, low-motion high-frequency actions, and clear milestone feedback) into the `T138` UI/WCAG polish before running full backend/frontend test suites and E2E resilience checks.
- **Human Review & Outcome**: Verified `220/220` backend tests, `0` `ruff` errors, `15/15` frontend tests, clean `tsc --noEmit && vite build`, live `200` on `:8080`/`:8081`, exact row-count persistence across `down`/`up` and `pg_dump`/`pg_restore`, and verified live `HTTP 503 DATABASE_UNAVAILABLE` + automatic `200` recovery on `docker compose stop/start db`.

### `P-16` — Deterministic Draft Auto-Scheduler (`FR-033`, `Batch 30`: `T146`–`T148`)
- **Date**: 2026-12-03
- **Spec Kit Phase**: `/speckit-implement T146-T148`
- **Model**: Gemini 4 Neon / Hydrogen
- **Intent**: Provide *Butikschef* with a one-click **"Auto-udfyld kladde"** solver (`POST /api/v1/schedules/{schedule_id}/auto-fill`) that populates compliant draft shifts across open store days while respecting Danish public holidays, `MIN_STAFFING_2`, opening/closing keyholder coverage, *Nyansat* supervision, approved unavailability/sickness, and contract weekly hours (including full-time 37h weekday priority and ~every 3rd weekend rotation).
- **Key Prompt Summary**: Directed the agent to implement `auto_schedule_service.py` strictly inside Layer 2 (`business/services/`) reusing `evaluate_schedule_compliance`, wire `PlanlaeggerPage.tsx` with a clear Danish summary/unresolved-issues modal, remove `auto-fill` from `DEFERRED_WAVE2_WAVE3_OPERATIONS`, and add full integration tests (`test_auto_schedule.py`).
- **Human Review & Outcome**: Verified `403`/`409` guards, holiday skipping, keyholder/min-2 staffing, absence avoidance, and full OpenAPI contract sync (`fae9779`).

### `P-17` — Hands-On QA Refinement Rounds 1–5 (`Batches 27–29, 31–32`: `T141`–`T145`, `T149`–`T169`)
- **Date**: 2026-12-03
- **Spec Kit Phase**: Cross-level Spec Sync (`spec.md`, `tasks.md`, `implementerings-batches.md`) + `/speckit-implement`
- **Model**: Gemini 4 Hydrogen (High) / Neon
- **Intent**: Systematically log every defect and UX gap discovered during manual desktop/mobile testing (`context/team/mistakes/noter_til_vores_system_der_skal_rettes_op_på.md`), translate them into Spec Kit tasks before coding (`T141`–`T145`, `T149`–`T169`), and resolve each batch with regression tests.
- **Key Prompt Summary**: Instructed the agent to keep `spec.md`, `tasks.md`, `implementerings-batches.md`, and `openapi.yaml` synchronised (`T1`) while adding `MIN_STAFFING_2` & `SHIFT_TYPE_HOURS`, deactivated-employee reactivation/deletion, light/dark mode contrast fixes, chat read/delivery receipts (*Leveret*/*Læst*) & live red nav action badges, moving absence approvals from *Fraværskalender* to *Utilgængelighed*, auto-releasing approved sick shifts with accurate error-red toast when `0` colleagues qualify, *"Markér alt som læst"* (`POST /api/v1/notifications/read-all`), full 9-person December seed, and excluding `BUTIKSCHEF` from payroll control/floor scheduling.
- **Human Review & Outcome**: Verified across committed batches (`02141b2`, `4a670f2`, `af5503d`, `28a6358`, `ae2196c`) with dedicated backend integration suites and frontend test suites (`batch27`–`batch32.test.mjs`).

### `P-18` — Mobile Web Push, Same-Day Split Shifts & Per-User Push Binding (`Batches 33–34`: `T170`–`T175`)
- **Date**: 2026-12-03
- **Spec Kit Phase**: `/speckit-implement T170-T172` & `T173-T175`
- **Model**: Gemini 4 Neon / Hydrogen
- **Intent**: Fix smartphone W3C Web Push delivery, resolve a real-world same-day split-shift edge case (`Laura` taking `10:00–14:30` before `14:30–19:00`), merge adjacent same-day shifts visually in *Teamoversigt*, and prevent cross-user push leakage on shared test devices.
- **Key Prompt Summary**: Enforced valid `mailto:` VAPID subjects and automatic stale `applicationServerKey` re-subscription + *"Send test-notifikation"* (`POST /api/v1/notifications/test-push`), adjusted `REST_11H` for contiguous same-workday shifts while preserving 11h rest between workdays, merged adjacent same-day non-sick shifts visually in `TeamoversigtPage.tsx`, and added `DELETE /api/v1/notifications/push-subscriptions` on logout + automatic re-bind on login/session restore.
- **Human Review & Outcome**: Verified with unit/integration/security tests and `batch33.test.mjs` / `batch34.test.mjs` (`39855aa`, `a369c40`).

### `P-19` — Think-Aloud Usability Test Iterations & Batch 35 Red-Thread Alignment (`T176`–`T182`)
- **Date**: 2026-12-04
- **Spec Kit Phase**: Post-verification Usability Refinement — Batch 35 (`T176`–`T182`) + Final `/speckit-converge`
- **Model**: Gemini 4 Hydrogen (XHigh)
- **Intent**: Translate empirical findings from the team's think-aloud usability test (`context/team/Brugertest/brugertest-resultater.md`) into cohesive UX, seed, and cross-artefact specification updates while keeping every architectural, GDPR, and labour-law guardrail intact.
- **Key Prompt Summary**: Team reviewed test observations and clarified design decisions across two alignment rounds: rename menu items (*Fraværsanmodning*, *Vagtoversigt*, *Chat*, keeping *Timer*), default staff swaps to *Nyt bytte*, add ~1.5s animated calculation loading on *Auto-udfyld kladde*, slim *Min vagtplan* into compact elongated shift rows with today-only inline *Stempel ind* / *Stempel ud* / finished status and click-through to *Vagtoversigt*, expand *Vagtoversigt* with staff-first *"Kun mine vagter"* default and clickable `<dialog>` shift details (co-workers, checklist, shift chat, *Byt vagt*, *Meld syg*, with iOS `safe-area` modal framing), simplify *Lønkontrol & eksport* (date-grouped chronological view starting on *Kræver kontrol*, skipping fully auto-approved days, hiding *Godkend* on already-approved entries, collapsed `<details>` budget panel), add explicit *Enter to submit* on login/password-change forms, and enrich December `time_entries` across all 8 floor staff in `seed.py`.
- **Human Review & Outcome**: Updated specs, tasks, and batches (`T176`–`T182`), rebuilt Docker containers, and verified `242/242` backend `pytest` tests (`0` `ruff` errors), clean `tsc --noEmit && vite build`, and `56/56` frontend tests (`batch35.test.mjs` + `docs/converge-report.md`).

### `P-20` — Architecture Diagram Audit & Layer 3 Web Push Gateway Hardening
- **Date**: 2026-12-13
- **Spec Kit Phase**: Pre-Submission Architecture & Cross-Artefact Consistency Audit (`T2 › 3, 4, 6, 7, 8`)
- **Model**: Gemini 4 Carbon (High) / Neon (High)
- **Intent**: Eliminate an architectural examination trap where outbound `pywebpush` HTTP calls still resided in Layer 2 (`business/services/notification_service.py`), fix visual/labelling precision on `docs/to-be-arkitekturdiagram.png`, and align every specification and summary document across the repository.
- **Key Prompt Summary**: Audited `docs/to-be-arkitekturdiagram.png` against the exam focus areas (`T2 › 1–10`) and source code; extracted outbound W3C Web Push HTTP delivery into a dedicated Layer 3 gateway (`backend/src/bodyshift/data/webpush_gateway.py` with `WebPushSender` / `send_vapid_web_push`), banned outbound network libraries (`pywebpush`, `requests`, `httpx`, `urllib.request`) from `business/` in `test_layer_boundaries.py` and `test_batch3_foundation.py`, regenerated `docs/to-be-arkitekturdiagram.png` with exact container-anchored arrows (including `Udvikler / Klient → swagger-ui :8081`, `HTTP(S) / WS(S)`, `depends_on: db (service_healthy)`, `SSOT (31 tabeller i alt)`, `62 paths / 82 ops`, and `Lag 3 → Browser Push Service`), and synchronised `README.md`, `CONTRIBUTE.md`, `plan.md`, `research.md`, `project_summary.md`, `converge-report.md`, and `realtime-and-external-interfaces.md`.
- **Human Review & Outcome**: Rebuilt `backend` in Docker and verified `ruff check src tests` (`0` errors) and full `pytest -q` (`242 passed`, `0 failed`, including `30 / 30` AST checks).

---

## 3. AI Architecture Decisions Evaluated by the Team (`T2 › 10`)

| Decision Area | Initial AI / Default Pattern | Team Review & Action | Verification Method & Rationale |
|---|---|---|---|
| **Authentication & Instant Offboarding (`US-01`, `T2 › 9`)** | Stateless `JWT` bearer tokens stored in `localStorage` and passed via `?token=` on WebSockets | **Modified by Team** → Stateful PostgreSQL `sessions` table with `HttpOnly; SameSite=Lax` cookies | Stateless JWTs cannot guarantee immediate lockout on employee deactivation (`US-01` AC2) without a DB lookup anyway, and `localStorage`/URL tokens expose credentials to XSS and access logs. Verified via same-origin Nginx WebSocket handshake and planned revocation test (`test_rbac_gdpr_revocation.py`). |
| **Private Calendar Sync (`US-07`, `T2 › 5`)** | RFC 5545 per-employee `.ics` subscription feed with rotatable token and `STATUS:CANCELLED` tombstones (instead of Google/Apple OAuth2) | **Verified & Kept** | Checked RFC 5545 `UID`/`SEQUENCE` cancellation semantics across Apple & Google Calendar. Keeps `docker compose up` 100 % self-contained without third-party OAuth secrets while revoking immediately when `calendar_token` is nulled on deactivation. |
| **Wave 1 Execution Granularity (`Principle I`)** | Single flat 16-story Wave 1 milestone | **Modified by Team** → Split into `Wave 1A` (7 stories), `Wave 1B` (7 stories), and `Wave 1C` (2 stories + audit) | Reduces integration risk before the `2026-12-16` deadline and gives three clean vertical demo milestones (Paper replacement → WhatsApp replacement → `salary.dk` payroll). |
| **Unpaid Break Placement in Supplements (`FR-031`, `CHK002`)** | Chronological midpoint placement of unpaid break minutes | **Modified by Team** → Deduct unpaid breaks from `Normaltimer` (non-supplement hours) first, then lowest-rate supplement hours | Midpoint placement could arbitrarily penalise evening/Saturday supplements when a shift crosses 18:00 or 15:00; normal-hours-first deduction is deterministic, fair to employees, and matches store payroll practice (`test_salary_csv.py`). |
| **Historical Payroll Immutability (`FR-032`, `CHK012`)** | Store only `total_gross_dkk` and `csv_sha256` in `payroll_exports` and recompute on re-download | **Modified by Team** → Persist immutable `csv_content` snapshot in `payroll_exports` (`pay_period UNIQUE`) | Recomputing on re-export would silently alter historical pay totals if `hourly_wage_dkk` or supplement rates are updated later; storing the frozen CSV snapshot guarantees exact audit repeatability. |
| **Acute Sick-Leave Activation & Recovery (`FR-022`, `CHK020`)** | Immediate active sick-reporting on employee click without confirmation or manager approval | **Modified by Team** → Mandatory confirmation modal, `AFVENTER_CHEF` manager approval before team release, and 15-min manager reversal grace window | Prevents accidental sick reports from disrupting floor coverage and ensures the store manager controls team-wide release while retaining a short undo window for misclicks. |
| **UI Craft & Accessibility Polish (`FR-006`, `T138`)** | Generic default Tailwind hex colours and ad-hoc component transitions | **Directed by Team** → Curated 19 UI design principles (`context/team/ui-designprincipper/designprincipper.md`) + Modern Web Guidance | Introduced perceptually uniform OKLCH tokens (`>= 4.5:1` AA contrast), global `tabular-nums`, iOS `safe-area` insets, `>= 44px` touch targets + `.hit-area-expand`, IME-safe `Enter` to submit, Danish skip link, and `< 300ms` interruptible/origin-aware transitions respecting `prefers-reduced-motion`. |
| **OpenAPI Schema Drift & Schema-Module DAG (`T125`, `T134`)** | FastAPI Pydantic defaults silently marking required error fields optional & cross-module circular schema import (`schedules` ↔ `planning`) | **Caught by Automated Gate & Refactored** → Removed optional defaults on `ComplianceConflictError` and enforced acyclic schema DAG (`planning` → `schedules` → `sick_reports`) | Guarantees Swagger UI (`:8081`) and `contracts/openapi.yaml` remain 100 % byte-level schema-compatible with `0` deferred endpoints (`test_openapi_sync.py`). |
| **Same-Day Adjacent Shifts & *Teamoversigt* (`T171`, `T173`)** | Strict `>= 660 min` `REST_11H` check between any two shift rows & separate rows per shift in *Teamoversigt* (blocking `10:00–14:30` + `14:30–19:00` or duplicating employee) | **Modified by Team** → Same-workday non-overlapping shifts treated as one workday in `REST_11H` and merged **visually** in `TeamoversigtPage.tsx` while keeping DB `shifts` rows separate | Preserves foreign-key integrity for `sick_reports` 15-min undo, shift checklists, and shift chat threads while presenting one clean daily shift (`10:00–19:00`) in *Teamoversigt* (`test_labour_law.py`, `batch34.test.mjs`). |
| **Shared-Device Web Push Leakage (`T174`)** | Browser `push_subscriptions` persisted per `endpoint` without unbinding on sign-out, causing prior manager alerts to push after switching accounts | **Caught in Mobile QA & Remediated** → `DELETE /api/v1/notifications/push-subscriptions` on `signOut()` + automatic `PushManager` re-bind on login/session restore | Ensures switching accounts (e.g. *Butikschef* Anna → *Butiksmedarbejder* Freja) on the same phone/browser never delivers manager push pop-ups to Freja (`test_chat_announcements_notifications.py`, `batch34.test.mjs`). |
| **Outbound Web Push Layer Boundary (`T2 › 4, 10`)** | Initial `NotificationService` (`T100`) imported `pywebpush` directly inside Layer 2 (`business/`), placing outbound HTTP I/O in the business layer | **Caught in Pre-Exam Audit & Refactored** → Extracted `backend/src/bodyshift/data/webpush_gateway.py` in Layer 3 (`data/`) and banned `pywebpush`/`requests`/`httpx`/`urllib.request` in `business/` via AST tests | Guarantees strict 3-layer separation where all external persistence and network I/O resides in Layer 3 (`data/`), while Layer 2 keeps pure quiet-mode & Danish notification domain logic (`test_layer_boundaries.py`, `242/242` backend tests passed). |

---

## 4. Completion Status

All **35 implementation batches (`T001`–`T182`)** across Wave 1A, Wave 1B, Wave 1C, Wave 2, Wave 3, Phase 22 Polish & Deliverables, Auto-Scheduler (`FR-033`), Post-Verification QA Refinement Rounds (`Phases 23–30`), and Think-Aloud Usability Test Refinements (`Phase 31 / Batch 35`) are complete and verified. See [docs/converge-report.md](./converge-report.md) for the final Spec Kit convergence audit (`182 / 182` tasks, `242` backend + `56` frontend tests passed).
