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

---

## 3. AI Architecture Decisions Evaluated by the Team (`T2 › 10`)

| Decision Area | Initial AI / Default Pattern | Team Review & Action | Verification Method & Rationale |
|---|---|---|---|
| **Authentication & Instant Offboarding (`US-01`, `T2 › 9`)** | Stateless `JWT` bearer tokens stored in `localStorage` and passed via `?token=` on WebSockets | **Modified by Team** → Stateful PostgreSQL `sessions` table with `HttpOnly; SameSite=Lax` cookies | Stateless JWTs cannot guarantee immediate lockout on employee deactivation (`US-01` AC2) without a DB lookup anyway, and `localStorage`/URL tokens expose credentials to XSS and access logs. Verified via same-origin Nginx WebSocket handshake and planned revocation test (`test_rbac_gdpr_revocation.py`). |
| **Private Calendar Sync (`US-07`, `T2 › 5`)** | RFC 5545 per-employee `.ics` subscription feed with rotatable token and `STATUS:CANCELLED` tombstones (instead of Google/Apple OAuth2) | **Verified & Kept** | Checked RFC 5545 `UID`/`SEQUENCE` cancellation semantics across Apple & Google Calendar. Keeps `docker compose up` 100 % self-contained without third-party OAuth secrets while revoking immediately when `calendar_token` is nulled on deactivation. |
| **Wave 1 Execution Granularity (`Principle I`)** | Single flat 16-story Wave 1 milestone | **Modified by Team** → Split into `Wave 1A` (7 stories), `Wave 1B` (7 stories), and `Wave 1C` (2 stories + audit) | Reduces integration risk before the `2026-12-16` deadline and gives three clean vertical demo milestones (Paper replacement → WhatsApp replacement → `salary.dk` payroll). |

---

## 4. Entries to Append During Upcoming Phases

*(Team members append curated entries here as each phase progresses — keep entries concise and exam-ready.)*

- **`P-05` (`/speckit-tasks` — Gemini 4 Neon)**: Dependency-ordered task list across `Wave 1A`, `Wave 1B`, `Wave 1C`, `Wave 2`, and `Wave 3`.
- **`P-06+` (`/speckit-implement` — Gemini 4 Neon / Hydrogen)**: Key implementation prompts (3-layer scaffold & AST test, Danish labour-law engine, swap/chat real-time flows, `salary.dk` CSV & RBAC/GDPR security suite) noting diffs reviewed and tests verified.
- **`P-Final` (`/speckit-converge` — Gemini 4 Carbon)**: Final gap audit against `spec.md`, `plan.md`, `tasks.md`, and `D1`–`D10` deliverables.
