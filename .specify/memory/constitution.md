<!--
Sync Impact Report (temporary review artifact — remove before committing if desired)
- Version change: 1.2.0 → 1.3.0 (MINOR — expanded Principle X & Implement Phase Gate from single-task-only execution to allow small cohesive batches such as Setup or a single User Story slice while preserving mandatory human approval of the agent's change summary, automated test verification, and manual system testing)
- Modified Principles:
  - X. Human Ownership, Visible Contribution & AI Transparency (updated execution unit from "one task at a time" to "one task or one small cohesive batch (e.g., Setup or a single User Story slice) at a time")
- Modified Sections:
  - Development Workflow & Quality Gates › Phase Gates › Implement
- Added Sections: None
- Removed Sections: None
- Follow-up TODOs / Deferred Items: None (optional follow-up: sync v1.3.0 reference and small-batch note in tasks.md / plan.md / research.md)
-->

# BodyShift Constitution

This constitution governs every spec, plan, task, test, and line of code in this repository. **BodyShift** is an internal shift-scheduling, shift-swap, shift-chat, and legal time-tracking web application built for an independent **The Body Shop** retail store, replacing manual paper schedules and private WhatsApp groups with a single, compliant digital platform (`TM1`, `TM2`, `T1`). Teacher requirements (`T1`, `T2`) are binding; team agreements (`TM1`–`TM3`, `TD`) apply wherever they do not conflict with them. `MUST`, `MUST NOT`, `SHOULD`, and `MAY` are used as in RFC 2119.

Every rule cites its source with the IDs below, followed by the relevant section headings or item numbers:

| ID | Source | Status |
|---|---|---|
| `T1` | `context/teacher/ITAR 3. semester eksamensopgave F26.pdf` (3rd-semester exam brief) | Binding |
| `T2` | `context/teacher/Fokusomraader_eksamensprojekt_SWA_ITI.pdf` (10 SWA & IT-Infrastructure exam focus areas) | Binding |
| `T3` | `context/teacher/Analyse og procesrækkefølge.md` (business/process red-thread guide) | Teacher guidance |
| `TM1` | `context/team/vagtplansystem-context-the-body-shop.md` (case context & Danish labour-law research) | Team agreement |
| `TM2` | `context/team/User Story.md` (5 epics, 19 Danish user stories `US-01`–`US-19`, VPC traceability & FURPS+) | Team agreement |
| `TM3` | `context/team/bpmn as-is/*.bpmn` & `context/team/bpmn to-be/*.bpmn` (AS-IS & TO-BE process models) | Team agreement |
| `TD` | Team decisions agreed in the constitution session on 2026-11-30 | Team agreement |

Each principle ends with its sources and whom it binds (`teacher` or `team`). Governance explains what that means for waivers and amendments.

## Core Principles

### I. Spec-Driven Development with GitHub Spec Kit

The system MUST be built with GitHub Spec Kit in this order: `Constitution → Specify → Clarify → Plan → Tasks → Implement → Converge`.

BodyShift MUST be specified as one unified MVP specification covering all 19 user stories (`US-01`–`US-19`). To protect delivery before the exam deadline (`2026-12-16`), `tasks.md` MUST organise implementation into three MoSCoW delivery waves: Wave 1 (16 *Must Have* stories), Wave 2 (2 *Should Have* stories: `US-08`, `US-09`), and Wave 3 (1 *Could Have* story: `US-17`).

Application code MUST NOT be written before `spec.md`, `plan.md`, and `tasks.md` exist. The spec defines *what* (users, stories, functional/non-functional requirements, success criteria); the plan defines *how* (architecture, components, data model, API contract, infrastructure).

Where code and spec disagree, the code MUST be treated as wrong until the spec is amended, and any change to requirements or design MUST be synchronised across all affected Spec Kit levels (`T1`: *"Husk at opdatere ændringer på alle niveauerne, hvis I ændrer krav, kode eller andet relevant"*).

`Clarify` MUST run before `Plan` and MUST settle `OQ-1` through `OQ-3`. `Implement → Converge` MUST repeat until the code matches `spec.md`, `plan.md`, `tasks.md`, and all acceptance criteria; every gap found in `Converge` becomes a new task.

*Rationale:* GitHub Spec Kit is the mandatory development method in *Systemudvikling*, and keeping all 19 stories in one spec while executing in MoSCoW waves guarantees a complete, working core system early.

Sources: `T1 › Systemudvikling` · `T2 › 10` · `TM2` · `TD` · **Binding:** teacher (Spec Kit workflow & cross-level sync); team (single MVP spec, MoSCoW waves)

### II. Danish User Stories with Acceptance Criteria & Danish UI

Every user story in `spec.md` MUST remain in **Danish**, preserve its `US-01`–`US-19` identifier from `TM2`, use the format `Som <rolle> ønsker jeg <mål>, så <fordel>`, satisfy INVEST, and include testable Given/When/Then (`Givet ... når ... så ...`) acceptance criteria.

BodyShift MUST serve two internal user groups (`T1 › Målgruppe`): **Butikschef** (Store Manager) and **Butiksmedarbejder** (Store Employee, 18+ full-time/part-time).

Language boundary: all engineering artefacts (this constitution, `spec.md` structure and requirements prose outside the Danish user stories, `plan.md`, `tasks.md`, source code, identifiers, OpenAPI descriptions, and commit messages) MUST be written in **English**. All **User Stories** (including their acceptance criteria) and **all user-facing UI text, labels, validation errors, notifications, and exports** MUST be in **Danish**.

*Rationale:* Keeping user stories and UI in Danish preserves 1:1 traceability to the Danish exam report, VPC, and BPMN models while keeping technical documentation and code clean and consistent in English.

Sources: `T1 › Målgruppe; Systemudvikling` · `TM2` · `TD` · **Binding:** teacher (≥2 internal target groups); team (Danish user stories & UI, English engineering artefacts)

### III. Three-Layer Backend Architecture

The backend MUST be structured into exactly three layers in separate Python packages/modules so the boundaries can be pointed to directly in code:

- **Presentation:** FastAPI REST endpoints, WebSocket handlers, auth/RBAC dependencies, and Pydantic DTOs (input validation, query parsing, JSON/CSV/ICS serialisation, HTTP status codes). MUST NOT contain business rules or SQL.
- **Business:** Domain models, services/use cases, the authoritative Danish labour-law and competency rule engine, notification dispatch logic, iCalendar (`.ics`) feed builder, and `salary.dk` CSV export builder. MUST NOT depend on FastAPI/HTTP or SQL/psycopg.
- **Data:** Repositories with parameterised SQL queries, row-to-domain mapping, transaction control, and PostgreSQL connection management. The ONLY layer allowed to talk to PostgreSQL.

Dependencies MUST point strictly downwards: `presentation → business → data`. A layer MUST NOT call a layer above it or bypass the layer below it.

Replacing the database MUST require changes only in the data layer and deployment/bootstrap configuration (`data/`, DB migrations/init, `pyproject.toml`, `docker-compose.yml`). Replacing the browser frontend MUST NOT require changes in the business or data layer.

`plan.md` MUST assign every backend component to exactly one layer and MUST document the store's current architecture analysis (`decisions`, `boundaries`, `conventions` per `T1` and `T2 › 1`).

*Rationale:* Three-layer architecture is the expected default in *Softwarearkitektur*, and strict unidirectional dependencies directly answer `T2 › 3` and `T2 › 4`.

Sources: `T1 › Softwarearkitektur og IT-infrastruktur` · `T2 › 1, 3, 4` · `TD` · **Binding:** teacher (three-layer default & current-architecture analysis); team (Python/FastAPI package split)

### IV. REST/JSON API, OpenAPI 3.0 Contract & Real-Time Interfaces

The presentation layer MUST expose a versioned REST/JSON API (`/api/v1/...`) as the sole data entry point for clients. Clients MUST NOT connect directly to PostgreSQL.

REST resources MUST mirror the BodyShift domain (`auth`, `employees`, `planning-periods`, `unavailability`, `schedules`, `shifts`, `swap-requests`, `sick-reports`, `chat`, `announcements`, `notifications`, `time-entries`, `payroll`, `calendar`) and follow HTTP method and status-code semantics. `plan.md` MUST document a worked URL/method/status-code example and a breaking-change versioning strategy (`T2 › 6`).

The API contract MUST be delivered as an **OpenAPI 3.0** specification file in the repository and served via **Swagger UI** from a Docker container started by `docker compose up`. Contract and implementation MUST NOT drift; `plan.md` MUST specify the sync mechanism, and automated contract tests MUST verify it.

Real-time shift chat (`US-14`), 1-to-1/group chat (`US-16`), and live in-app notifications MUST use **WebSockets** for genuine browser push, authenticated via the same server-side session cookie (tokens MUST NOT be placed in WebSocket URL query strings).

External boundaries (`T2 › 5`, `TM3`) MUST remain loosely coupled and standards-based:

- **Private calendar sync (`US-07`, `TM3`):** Per-employee RFC 5545 iCalendar (`.ics`) subscription feed protected by an unguessable, rotatable secret token (using stable `UID`, incrementing `SEQUENCE`, and `STATUS:CANCELLED` for updates/swaps), plus direct `.ics` download.
- **Payroll export (`US-19`, `TM3`):** Structured `salary.dk`-compatible CSV export (UTF-8 with BOM for Excel compatibility) containing approved hours and supplements per employee, generated within 3 seconds.
- **OS pop-up push notifications (`US-03`, `US-06`, `US-11`–`US-16`):** W3C Web Push API with VAPID keys and a PWA Service Worker to deliver OS-level notification pop-ups when the app is closed, backed by persistent in-app notifications over WebSocket when Web Push is unavailable or declined, and always enforcing user quiet-hours/day-off notification preferences (`US-16`) server-side.

*Rationale:* Open standards (REST/OpenAPI 3.0, WebSockets, RFC 5545 `.ics`, W3C Web Push, CSV) let BodyShift run 100 % locally via `docker compose up` with zero third-party vendor lock-in while fulfilling every external boundary in the TO-BE BPMN diagrams.

Sources: `T1 › Softwarearkitektur og IT-infrastruktur` · `T2 › 5, 6` · `TM1` · `TM2 › US-07, US-14, US-16, US-19` · `TM3` · `TD` · **Binding:** teacher (documented REST API & boundaries); team (OpenAPI 3.0, WebSockets, `.ics`, Web Push/VAPID, `salary.dk` CSV)

### V. PostgreSQL Single Source of Truth (SSOT) & Persistence

All runtime data — employees, competencies, sessions, planning periods, unavailability/vacation requests, draft and published schedules, shifts, shift templates, rule-override audit logs, swap requests, sick reports, chat threads/messages, announcements and read receipts, notifications, checklist/handover items, time entries, deviation approvals, and payroll export records — MUST be stored in **PostgreSQL** (`postgres:17-alpine`) as the single source of truth (`SSOT`).

`plan.md` MUST justify the choice of a relational ACID database for structured scheduling, legal compliance, and auditable time-tracking data (`T1`, `T2 › 7`, `T3`).

Database schema initialisation and realistic development seed data MUST be created automatically on `docker compose up`.

Data MUST survive container restarts using a named Docker volume. What happens to data on shutdown and how to run backup and restore (`pg_dump` / `pg_restore`) MUST be documented in `README.md` (`T2 › 7`, `TM2 › FURPS+`).

When the database or backend is unreachable, the application MUST surface a clear Danish error message without silent data loss (`T2 › 8`, `TM2 › FURPS+`).

BodyShift is scoped to **one independent The Body Shop store** (`TM1`). Multi-store multi-tenancy is explicitly out of scope for MVP (`TD`).

*Rationale:* Eliminating split truth across paper schedules and WhatsApp is the core root-cause fix (`T3 › 5 Why's`), and ACID relational integrity is essential for legally auditable schedules and working hours.

Sources: `T1 › Softwarearkitektur og IT-infrastruktur` · `T2 › 7, 8` · `T3` · `TM1` · `TM2 › US-06, FURPS+` · `TM3` · `TD` · **Binding:** teacher (justified DB, persistence/backup, failure behaviour); team (PostgreSQL 17, single-store scope)

### VI. Authoritative Danish Labour-Law & Competency Engine in the Business Layer

All Danish labour-law rules and store competency constraints MUST be implemented once in the backend business layer (`business/rules/`) and enforced server-side on draft editing, publishing (`US-04`–`US-06`), swap eligibility and approval (`US-10`, `US-11`), and acute sick coverage (`US-13`):

- **Daily rest:** Minimum **11 consecutive hours** of rest per 24-hour period.
- **Weekly day off:** Minimum **1 weekly day off** per 7-day period (maximum 6 consecutive working days).
- **Maximum working time:** **48-hour rule** — maximum 48 hours/week average over a 4-month reference period (including overtime).
- **Mandatory break:** Minimum **30-minute contiguous unpaid break** required on shifts of **6 hours or longer** (`>= 6 hours` / `>= 360 minutes` gross duration — store policy stricter than the statutory `> 6 hours` minimum).
- **Conflict protection:** No double-booking and no scheduling on approved vacation, registered sickness, or locked unavailability.
- **Store competencies:** Opening and closing coverage MUST include at least one employee with the *Åbne-/lukkeansvarlig* tag; an employee with the *Nyansat* tag MUST NOT work alone (requires ≥1 experienced colleague on overlapping coverage).

Any rule violation MUST block saving/publishing by default and return a clear Danish explanation naming the specific rule violated (`US-05`).

**Emergency override (`US-05`, `US-11`):** Only a **Butikschef** MAY override an active warning, MUST supply a non-empty written justification, and the backend MUST record an immutable audit-log entry (rule violated, timestamp, manager ID, justification).

**Legal time tracking (`TM1`, `US-18`, `US-19`):** Per Danish time-tracking law (effective 1 July 2024), the backend MUST prevent simultaneous double clock-in, calculate actual worked duration, track deviation approval status with immutable approval history (who approved and when), and retain historical shift and time records when an employee is deactivated (`US-01`).

The frontend MUST NEVER be the authority on rule validation, swap eligibility, or payroll totals.

*Rationale:* The employer bears legal liability even for voluntary shift swaps (`TM1`), so centralising rule enforcement in the business layer guarantees identical, auditable compliance across every client and workflow.

Sources: `TM1 › 1. Kabalen` · `TM2 › US-01, US-05, US-10, US-11, US-13, US-18, US-19` · `TM3` · `TD` · **Binding:** team (domain & Danish legal compliance rules)

### VII. Security, Privacy (GDPR) & Production Readiness

The application MUST be production-ready: verified free of critical defects and security vulnerabilities, with documented evidence (`T1`, `T2 › 2, 9`).

- **Authentication (`401 Unauthorized`):** Server-side sessions stored in PostgreSQL and transmitted via `HttpOnly`, `SameSite=Lax` cookies (`Secure` flag enabled under HTTPS/production). Passwords MUST be hashed using `Argon2id` or `bcrypt` with per-user salts.
- **Immediate revocation (`US-01`):** Deactivating an employee profile MUST immediately delete/invalidate all active sessions in PostgreSQL, terminate or reject WebSocket access, and revoke the employee's `.ics` calendar token while preserving historical shift and time-tracking data.
- **Authorisation / RBAC (`403 Forbidden`):** Every protected endpoint and WebSocket channel MUST strictly separate `401 Unauthorized` (missing, invalid, expired, or deactivated session) from `403 Forbidden` (authenticated user lacking the required role or ownership, e.g., *Butiksmedarbejder* calling *Butikschef* endpoints or reading another employee's private records).
- **GDPR & Privacy:** Private phone numbers MUST NOT be collected for sharing or exposed to colleagues (`US-01`, `US-02`, `US-16`). Wage rates and personal time/deviation records MUST NOT be exposed to other employees (`US-07`).
- **Secrets management (`T2 › 9`):** Passwords, database credentials, session secrets, and VAPID private keys MUST NEVER be committed to source code or Git history. Secrets MUST be injected via environment variables (`.env` gitignored; `.env.example` committed with placeholders; clearly marked local dev defaults in `docker-compose.yml` that are never real production secrets). A secret-leak incident and rotation procedure MUST be documented in `README.md`.

**Prioritised Quality Attributes (`T2 › 2`, `TM2 › FURPS+`, `TD`):**

1. **Security & Privacy (GDPR):** `401`/`403` RBAC, `HttpOnly` sessions, hashed passwords, zero exposed private phone numbers/wages, zero secrets in Git.
2. **Data Integrity & Legal Compliance:** Single PostgreSQL SSOT, server-side labour-law engine, immutable override and time-approval audit logs, persistent volumes with backup/restore.
3. **Performance & Mobile-First Usability:** Schedule view, rule checks, and chat history respond in **< 2 seconds** under normal load; `salary.dk` CSV export completes in **< 3 seconds**; mobile-first PWA UX for employees and desktop/tablet planning UX for the manager.

*Deliberately deprioritised in MVP:* Multi-store multi-tenancy and multi-node high-availability clustering (justified by single-store scope; cloud vs. on-prem production hosting trade-offs MUST be documented in `plan.md` per `T2 › 8`).

*Rationale:* `T1` explicitly raises the bar from prototype to production-ready application, and `T2 › 2` and `T2 › 9` assess concrete, measurable quality attributes, `401` vs. `403`, and secret hygiene.

Sources: `T1 › Softwarearkitektur og IT-infrastruktur` · `T2 › 2, 8, 9` · `TM1` · `TM2 › US-01, US-02, US-07, FURPS+` · `TD` · **Binding:** teacher (production readiness, 401/403, secrets, quality attributes); team (HttpOnly PostgreSQL sessions, attribute ranking)

### VIII. Mobile-First PWA Frontend & One-Command Docker Compose

The frontend MUST be a **mobile-first Progressive Web App (PWA)** built with **React + TypeScript + Vite + Tailwind CSS** and served by an **Nginx** container in Docker. It MUST provide an app-like mobile experience (installable manifest, Service Worker for Web Push, touch-friendly mobile navigation for employees) alongside an efficient desktop/tablet planning view for the manager (`US-04`, `US-07`, `TD`).

All runtime services (PostgreSQL, backend API/WebSocket server, Swagger UI, and Nginx frontend/reverse proxy) MUST be defined in a single `docker-compose.yml`.

From a fresh clone, a single `docker compose up` MUST build and start the entire system with zero manual steps (no manual DB import and no hand-edited config files).

Containers MUST resolve each other by compose service name on an internal Docker network; only necessary entry ports MAY be published to the host, and explicit start-up ordering MUST ensure PostgreSQL is healthy before the backend starts (`healthcheck` + `depends_on: condition: service_healthy`) (`T2 › 8`).

*Rationale:* One-command `docker compose up` is a binding exam requirement (`T1`, `T2 › 8`), and a React/TS/Tailwind PWA delivers genuine smartphone usability and OS push pop-ups across all 19 stories while keeping presentation cleanly decoupled from the backend.

Sources: `T1 › Softwarearkitektur og IT-infrastruktur` · `T2 › 8` · `TM2 › US-07, FURPS+` · `TD` · **Binding:** teacher (Docker Compose, networking, startup order); team (React/TS/Tailwind PWA in Nginx)

### IX. Automated Verification: Business Rules, API Contract & Security

Every rule in the Danish labour-law and competency engine, override logger, `.ics` feed builder, and `salary.dk` payroll calculator MUST have automated unit tests (`pytest`) covering boundary conditions (including 10h59m vs. 11h00m rest, 6 vs. 7 consecutive days, 48-hour 4-month rolling average, 5h59m vs. 6h00m shift break, solo *Nyansat*, and missing *Åbne-/lukkeansvarlig*).

Every REST endpoint MUST have automated integration/contract tests checking status codes, filter/query behaviour, and JSON responses against the OpenAPI 3.0 contract, plus automated tests for WebSocket chat/notification delivery.

Dedicated **Security & GDPR tests** MUST verify:

- The `401 Unauthorized` vs. `403 Forbidden` matrix across *Butikschef* and *Butiksmedarbejder* routes.
- Immediate revocation of HTTP sessions, WebSocket connections, and `.ics` calendar tokens upon employee deactivation (`US-01`).
- Non-leakage of password hashes, private phone numbers, and other employees' wages or time records.

Test-first (TDD) is not mandatory; tests MAY be written in the same task as implementation, but a task is NOT done and code MUST NOT be pushed to `main` while tests fail. `Converge` MUST NOT mark a user story done while its tests fail. Test execution commands MUST be documented in `CONTRIBUTE.md`.

*Rationale:* Automated rule, contract, RBAC, and GDPR tests are the concrete evidence that BodyShift is accurate (`US-05`), contract-aligned (`T2 › 6`), and production-ready (`T1`, `T2 › 2, 9`).

Sources: `T1 › Softwarearkitektur og IT-infrastruktur` · `T2 › 2, 6, 9` · `TM2 › US-01, US-05, FURPS+` · `TD` · **Binding:** teacher (production-ready verification); team (pytest policy, security/GDPR & contract test suite)

### X. Human Ownership, Visible Contribution & AI Transparency

AI is expected throughout Spec Kit and coding. The coding agent MUST implement **one task or one small cohesive batch (e.g., Setup or a single User Story slice) at a time**, and the team member running it MUST approve the agent's summary of changes against the automated test results and ongoing manual verification of the system before committing.

Every team member MUST author commits to the repository using a consistent Git identity and MUST be able to explain and critically evaluate any part of the system at the exam, including AI-generated code (`T1`, `T2 › 10`).

`plan.md` MUST document all major architecture decisions with rationale and rejected alternatives (at minimum: language/framework, PostgreSQL choice, three-layer boundaries, `HttpOnly` cookie sessions vs. JWT, WebSockets vs. polling, `.ics` feed vs. Google OAuth2, PWA/Web Push, OpenAPI sync mechanism, data persistence/backup, and cloud vs. on-prem hosting). It MUST explicitly record **at least one architecture decision proposed by AI that the team modified or independently verified and kept**, as well as **the biggest remaining weakness of the architecture in production** (`T2 › 10`).

**Prompt Log (`docs/prompt-log.md`):** The team MUST maintain `docs/prompt-log.md` throughout development, capturing curated key prompts, their intent, Gemini 4 model selection (`Carbon` for architecture/plan/final converge, `Neon` for specs/tasks/core & security implementation, `Hydrogen` for routine CRUD/UI/docs), and human review outcomes, ready for direct inclusion in the exam report (`T1`, `T2 › 10`).

All ten `T2` focus areas MUST be answerable directly from artefacts committed in this repository.

*Rationale:* Both the written report (`T1`) and oral examination (`T2 › 10`) directly assess prompt intentionality, architectural ownership, and individual Git contribution.

Sources: `T1 › Metodeafsnit; Systemudvikling; Softwarearkitektur og IT-infrastruktur` · `T2 › 10` · `TD` · **Binding:** teacher (key prompts in report, ownership, T2 coverage); team (small-batch/task review, `docs/prompt-log.md`, model policy)

## Mandatory Scope & Deliverables

Every item below is a binding scope checkpoint for `Converge` before submission.

### User Story Coverage & MoSCoW Delivery Waves (`TM2`, `TD`)

All 19 Danish user stories MUST be specified in the unified MVP `spec.md` and implemented in the wave order below:

| Epic | Stories | Priority & Implementation Wave |
|---|---|---|
| **E1: Brugeradgang, medarbejderprofiler & kompetencer (GDPR)** | `US-01`, `US-02` | Wave 1 — Must Have (2) |
| **E2: Vagtplanlægning, utilgængelighed & automatisk regelkontrol** | `US-03`, `US-04`, `US-05`, `US-06`, `US-07` | Wave 1 — Must Have (5) |
| **E2 (extended planning & absence overview)** | `US-08`, `US-09` | Wave 2 — Should Have (2) |
| **E3: Vagtbytte, ledige vagter & akut sygdomsdækning** | `US-10`, `US-11`, `US-12`, `US-13` | Wave 1 — Must Have (4) |
| **E4: Intern kommunikation, kontekstbaseret vagtchat & drift** | `US-14`, `US-15`, `US-16` | Wave 1 — Must Have (3) |
| **E4 (shift checklists & handover notes)** | `US-17` | Wave 3 — Could Have (1) |
| **E5: Digital tidsregistrering, afvigelser & løngrundlag** | `US-18`, `US-19` | Wave 1 — Must Have (2) |

*Note:* Analytics/Tableau dashboards are explicitly NOT part of BodyShift's scope (`TD`), as the team covers *Forretningsudvikling og innovation* and *Forretningsprocesser og optimering* for *Forretningsdesign og analytics* (`T1`, `T3`).

### Deliverables in the GitHub Repository (`T1`, `T2`, `TD`)

| ID | Deliverable |
|---|---|
| `D1` | Source code (3-layer backend + React/TS/Tailwind PWA frontend) with test-verified, team-approved commits from every group member |
| `D2` | `README.md` with full system architecture diagram, end-to-end request trace, `docker compose up` guide, DB persistence/backup/restore procedure, and secret-rotation procedure |
| `D3` | `CONTRIBUTE.md` (exact filename) with developer workflow, test commands, commit conventions, and Gemini 4 model-selection guide |
| `D4` | Swagger UI running in a Docker container via `docker compose up` |
| `D5` | OpenAPI 3.0 specification file in the repository kept in sync with the implemented API |
| `D6` | Spec Kit artefacts: this constitution, plus `spec.md`, `plan.md`, and `tasks.md` under `specs/` |
| `D7` | All 19 Danish User Stories (`US-01`–`US-19`) with Given/When/Then acceptance criteria |
| `D8` | Final `Converge` verification report committed in the repository (what is implemented, tested, and any remaining gaps) |
| `D9` | `docs/prompt-log.md` containing the curated selection of key prompts, model usage, and AI architecture decision reviews for the exam report |
| `D10` | `docker-compose.yml` and Dockerfiles building and starting the full stack cleanly from a fresh clone |

**Exam Submission (`T1 › Aflevering`):** Written report (maximum 30 standard pages of 2,400 characters excluding front page, TOC, bibliography, references, and appendices; Harvard referencing; link to GitHub repository) due in Wiseflow on **2026-12-16 at 12:00**.

### Technology Stack (`T1`, `T2`, `TD`)

| Concern | Decision | Source |
|---|---|---|
| Architecture | Three-layer backend (`presentation` → `business` → `data`) + decoupled SPA/PWA frontend | `T1`, `T2 › 4`, `TD` |
| Backend language & framework | Python 3.13 + FastAPI on Uvicorn | `TD` |
| Database & driver | PostgreSQL 17 (`postgres:17-alpine`) + `psycopg[binary]` 3.2+ | `T1`, `T2 › 7`, `TD` |
| Auth & password security | PostgreSQL server-side sessions (`HttpOnly`, `SameSite=Lax`, `Secure` in prod) + `Argon2id`/`bcrypt` | `T1`, `T2 › 9`, `TM2 › US-01`, `TD` |
| API contract & docs | OpenAPI 3.0 specification + Swagger UI in a Docker container | `T1`, `T2 › 6`, `TD` |
| Real-time & push | WebSockets (chat & live in-app notifications) + W3C Web Push (VAPID via `pywebpush`) + Service Worker | `TM2 › US-14, US-16`, `TD` |
| External interfaces | RFC 5545 `.ics` per-employee subscription feed (rotatable token) + `salary.dk` CSV export | `T2 › 5`, `TM2 › US-07, US-19`, `TM3`, `TD` |
| Frontend | React + TypeScript + Vite + Tailwind CSS (mobile-first PWA), served by Nginx container | `T1`, `T2 › 8`, `TM2 › US-07`, `TD` |
| Runtime & orchestration | Docker & Docker Compose (`docker compose up`) with healthchecks & internal network | `T1`, `T2 › 8`, `TD` |
| Automated testing | `pytest` (business-rule unit tests, API/OpenAPI contract tests, WebSocket tests, RBAC `401`/`403` & GDPR tests) | `T1`, `T2 › 2, 6, 9`, `TD` |

## Development Workflow & Quality Gates

### Phase Gates (`T1 › Systemudvikling`, `TD`)

- **Specify:** All 19 Danish user stories meet Principle II, include Given/When/Then criteria, and cover Mandatory Scope.
- **Clarify:** MUST run before `Plan` and resolve `OQ-1` through `OQ-3`.
- **Plan:** MUST pass the Constitution Check below before research and again after design, and resolve `OQ-4` and `OQ-5`.
- **Tasks:** Small, concrete, dependency-ordered tasks grouped by user story and structured into Wave 1 (Must), Wave 2 (Should), and Wave 3 (Could), including all unit, contract, and security tests required by Principle IX.
- **Checklist & Analyze:** `/speckit-checklist` and `/speckit-analyze` MUST run at least once before `Implement` to verify quality and cross-artefact consistency across `constitution.md`, `spec.md`, `plan.md`, and `tasks.md`.
- **Implement:** Execute one task or one small cohesive batch (e.g., Setup or a single User Story slice) at a time; the team member running the agent approves the agent's change summary against passing automated tests and ongoing manual browser/mobile testing before committing.
- **Converge:** Verify the implementation against `spec.md`, `plan.md`, `tasks.md`, OpenAPI contract, security/GDPR rules, and all 19 stories' acceptance criteria; gaps become new tasks; repeat until closed and commit the final report (`D8`).

### Constitution Check

Every `plan.md` MUST answer yes to each gate below or explicitly record and justify any non-teacher-bound exception in Complexity Tracking. Violations of teacher-bound rules are NOT permitted.

| Gate | Question |
|---|---|
| `I` | Is `spec.md` clarified (`OQ-1`–`OQ-3`), do `plan.md` and `tasks.md` exist before code, and are tasks organised into MoSCoW waves? |
| `II` | Are all 19 stories in Danish (`Som ... ønsker jeg ..., så ...`), INVEST-compliant with Given/When/Then criteria, and is the UI Danish while engineering artefacts are English? |
| `III` | Does every backend component live in exactly one layer (`presentation`/`business`/`data`) with strictly downward calls, and is the current architecture (`T2 › 1`) documented? |
| `IV` | Do all clients use only the versioned REST/JSON API + WebSockets, is OpenAPI 3.0 synced with Swagger UI in Docker, and are `.ics`, `salary.dk` CSV, and Web Push boundaries clean? |
| `V` | Is all runtime data stored in PostgreSQL 17 as SSOT, with automatic init/seed, named volume persistence, backup/restore docs, and clean DB-failure handling? |
| `VI` | Are all Danish labour-law rules (11h, weekly day off, 48h/4m, >=6h break), competency checks, logged emergency overrides, and legal time tracking enforced once in `business/rules/`? |
| `VII` | Are `HttpOnly` PostgreSQL sessions, `Argon2id`/`bcrypt`, immediate deactivation revocation, `401` vs. `403` RBAC, GDPR field protection, and zero-secrets-in-Git enforced? |
| `VIII` | Is the frontend a mobile-first React/TS/Tailwind PWA in Nginx, and does `docker compose up` start the full stack cleanly from a fresh clone with healthchecks? |
| `IX` | Are `pytest` unit tests (labour/competency rules), OpenAPI contract tests, WebSocket tests, and `401`/`403`/GDPR security tests planned and passing? |
| `X` | Are architecture decisions recorded with rationale (including ≥1 AI decision reviewed/changed and the biggest weakness), and is `docs/prompt-log.md` maintained? |

### Commits and Review (`TD`, `T1`)

- Team members commit directly to `main`; pull requests are not required.
- Before every commit, the member MUST approve the agent's summary of changes against the automated test suite results and ongoing manual testing of affected workflows. Any change to Dockerfiles, `docker-compose.yml`, Nginx config, or database schema MUST also be verified with `docker compose up`.
- Commit messages SHOULD reference the task ID (e.g., `feat(T012): enforce 11-hour rest rule in shift validator`).
- The team reviews recent commits together at team check-ins and updates `docs/prompt-log.md` for key prompts.

### Definition of Done for a User Story

- Every Given/When/Then acceptance criterion is met and confirmed in `Converge`.
- All unit, integration/contract, and RBAC/GDPR security tests for the story pass.
- The OpenAPI 3.0 contract matches the implementation and renders accurately in Swagger UI.
- The UI works cleanly on mobile viewport (smartphone) and desktop/tablet in Danish.
- The full system starts cleanly from a fresh clone via `docker compose up`.
- `README.md`, `CONTRIBUTE.md`, and `docs/prompt-log.md` are updated where affected.
- Every group member can explain the implemented change.

## Governance

- **Precedence (`T1`, `T2`, `TD`):** Teacher requirements (`T1`, `T2`, `T3`) take precedence first, followed by this constitution, team context (`TM1`–`TM3`), `spec.md`, `plan.md`, `tasks.md`, and finally code. Any conflict with a teacher requirement MUST be resolved in favour of the teacher requirement and logged in Open Questions; it MUST NEVER be resolved silently.
- **Waivers & Amendments:** Teacher-bound rules MUST NOT be waived in Complexity Tracking or weakened by amendment. Team-bound rules MAY be amended by running `/speckit-constitution`, committing the amended file to `main` with the semantic version bump and rationale in the commit message, and reviewing it at the next team check-in. Closing an Open Question constitutes an amendment.
- **Traceability:** Every rule MUST cite its source ID (`T1`–`T3`, `TM1`–`TM3`, `TD`).
- **Versioning:** Semantic versioning (`MAJOR.MINOR.PATCH`). `MAJOR`: backward-incompatible governance or principle removal/redefinition. `MINOR`: new principle/section added or materially expanded guidance. `PATCH`: clarifications, wording, or non-semantic refinements.
- **Compliance Review:** Conducted at every `plan.md` Constitution Check, at every `Converge` pass, at team check-ins, and as a final pre-submission audit against Mandatory Scope & Deliverables before **2026-12-16 12:00**.
- **Runtime Developer Guidance:** Day-to-day setup, test execution, commit conventions, and Gemini 4 model selection belong in `CONTRIBUTE.md`.

**Version**: 1.3.0 | **Ratified**: 2026-11-30 | **Last Amended**: 2026-12-01

## Open Questions

All initial open questions (`OQ-1`–`OQ-5`) have been formally resolved and closed on **2026-11-30** ahead of implementation. No open governance questions remain:

- **OQ-1 (Labour-Law Calculation Details — Resolved 2026-11-30, amended 2026-12-01 in `spec.md` & `research.md › R-09`):** Rolling 17-week (`119-day`) net-hours average (deducting unpaid breaks; closed linked `time_entries` replace planned `shifts` hours to prevent double-counting); minimum 30-minute contiguous unpaid break required on shifts of 6 hours or longer (`>= 6 hours` / `>= 360 min` gross duration — store policy stricter than the statutory `> 6 hours` minimum); at least one assigned, non-sick *Åbne-/lukkeansvarlig* required continuously during the first 30 minutes from store opening and final 30 minutes until store closing on every open business day (live warning during incremental `KLADDE` shift creation, hard-blocked on publish, published-shift edits/deletions, and swaps/claims).
- **OQ-2 (Store Operating Rules & Timeouts — Resolved 2026-11-30 in `spec.md` & `data-model.md`):** Opening hours configurable per weekday by *Butikschef*, seeded to Mon–Fri `10:00–19:00`, Sat–Sun `10:00–16:30`, with Danish public holidays computed algorithmically and closed by default; colour-coded shift types seeded to *Åbnevagt*, *Mellemvagt*, *Lukkevagt*, and *Vareopfyldning*; passing a planning period's wish deadline locks employee self-service edits (including overlapping periods) while *Butikschef* can still record agreed changes on their behalf; swap requests expire in `AFVENTER_KOLLEGA` at `LEAST(created_at + 24h, shift.starts_at - 2h)` and in `AFVENTER_CHEF` at `shift.starts_at`.
- **OQ-3 (`salary.dk` CSV Specification & Supplements — Resolved 2026-11-30 in `spec.md`, `research.md › R-09` & `contracts/realtime-and-external-interfaces.md`):** Calendar-month pay periods (`YYYY-MM`); UTF-8 with BOM CSV using semicolon (`;`) delimiters, Danish decimal commas, `CRLF`, and exact Danish headers (`MedarbejderID;Navn;E-mail;Lønperiode;Normaltimer;Aftentimer;Lørdagstimer;Søn- og helligdagstimer;Timeløn (DKK);Tillæg (DKK);Bruttoløn (DKK)`); manager-configurable fixed DKK/hour supplement rates seeded to weekday after 18:00 (`+29 kr./t`), Saturday after 15:00 (`+52 kr./t`), and all day Sunday & Danish public holidays (`+58 kr./t`, taking precedence); hard-blocked (`409 Conflict`) while any open clock-in or unapproved/returned time entry remains in the pay period.
- **OQ-4 (Web Push HTTPS Demo & VAPID Lifecycle — Resolved 2026-11-30 in `plan.md › Section 5` & `research.md › R-07`):** `http://localhost:8080` provides a W3C Secure Context on laptop browsers; live smartphone PWA/Web Push demos expose Nginx `:8080` via an ephemeral trusted HTTPS tunnel (`cloudflared tunnel --url http://localhost:8080`); `.env.example` keeps VAPID keys blank, and on fresh `docker compose up` the backend auto-generates an ephemeral local ECDSA P-256 VAPID keypair persisted in `store_settings` (`bodyshift_pgdata`) while production injects keys via secret storage.
- **OQ-5 (Current Store Architecture Baseline — Resolved 2026-11-30 in `plan.md › Section 1` & `research.md › R-01`):** Documented the Frederiksberg Centret AS-IS landscape (physical backroom paper schedule + private consumer WhatsApp group + external `salary.dk`/bookkeeper, with Anna Jacobsen managing remotely from the Faroe Islands), verified via informant inquiry with Jasmina and two empirical operational observations, defining boundaries to The Body Shop central warehouse/POS (unchanged, out of scope), WhatsApp (retired and replaced), and `salary.dk` (preserved via CSV export).
