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
- **Review & Remediation Outcome** *(pending final human diff review & commit)*: The AI critical review identified and remediated ten concrete defects before acceptance: (1) nested duplicate FastAPI lifespans across `async_client`/`manager_client`/`employee_client` fixed via a single shared `started_app` fixture, (2) fail-safe PostgreSQL schema & pool cleanup on partial setup failure + `options=` URL merging, (3) AST false negatives on `importlib.import_module(name=..., package=...)` + `pydantic`/`uvicorn` bans in `business`, (4) `StoreOpeningHour` non-nullable OpenAPI parity in `types.ts`, (5) `buildUrl` query merging, stopping `4xx` responses from clearing `503` DB outages, and monotonic concurrent request ordering in `client.ts`, (6) generation- and user-scoped `AuthSessionStore` / `NotificationStore` / `createWebSocketController` with logout & user-switch wipe of private toasts/timers, stale in-flight request cancellation, immediate `4403` enforcement, and `ping`/`pong` timeout, (7) keyboard accessibility (`Escape`, click-outside, drawer Tab focus trap & focus restoration, non-colour-only toast indicators, `44px` touch targets, exact route matching), (8) replacing premature inline `T031` login/password forms in `App.tsx` with clearly labelled Danish foundation placeholders, (9) adding this `P-10` log entry, and (10) adding committed automated frontend regression tests (`frontend/tests/foundation.test.mjs`).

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

---

## 4. Entries to Append During Upcoming Phases

*(Team members append curated entries here as each phase progresses — keep entries concise and exam-ready.)*

- **`P-08+` (`/speckit-implement` — Gemini 4 Neon / Hydrogen)**: Key implementation prompts (Phase 2 foundation & AST layer-boundary test, Danish labour-law engine, swap/chat real-time flows, `salary.dk` CSV & RBAC/GDPR security suite) noting diffs reviewed and tests verified.
- **`P-Final` (`/speckit-converge` — Gemini 4 Carbon)**: Final gap audit against `spec.md`, `plan.md`, `tasks.md`, and `D1`–`D10` deliverables.
