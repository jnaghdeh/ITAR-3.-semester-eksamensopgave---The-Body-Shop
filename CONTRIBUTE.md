# Contributing to BodyShift

This document defines the team development workflow, architectural guardrails, automated test commands, Git commit conventions, and Gemini 4 model-selection policy for **BodyShift** (Deliverable `D3`, Constitution Principles III, IV, IX, and X).

---

## 1. Spec Kit Workflow

Every feature change in BodyShift follows the governed Spec Kit lifecycle rather than ad-hoc prompting:

```text
/speckit-constitution  ->  /speckit-specify  ->  /speckit-clarify  ->  /speckit-plan
        ->  /speckit-tasks  ->  /speckit-checklist  ->  /speckit-analyze
        ->  /speckit-implement  ->  /speckit-converge
```

1. **Constitution (`.specify/memory/constitution.md`)**: Non-negotiable architectural, security, GDPR, language (Danish UI / English code & engineering docs), and testing rules.
2. **Specification & Clarification (`specs/001-bodyshift-mvp/spec.md`)**: All 19 Danish user stories (`US-01`–`US-19`), functional requirements (`FR-001`–`FR-033`), and closed domain rules (`OQ-1`–`OQ-5`).
3. **Plan & Contracts (`plan.md`, `data-model.md`, `contracts/openapi.yaml`, `contracts/realtime-and-external-interfaces.md`)**: Authoritative 3-layer design, PostgreSQL 17 schema, and OpenAPI `3.0.3` contract.
4. **Tasks (`tasks.md`)**: Dependency-ordered tasks (`T001`–`T182`) grouped into MoSCoW waves (`Wave 1A`, `Wave 1B`, `Wave 1C`, `Wave 2`, `Wave 3`, `Phase 22`) and post-verification refinement & auto-scheduler phases (`Phases 23–31`).
5. **Implement & Converge**: Execute one coherent task or small batch at a time, run automated tests, approve the agent's change summary against test results and manual browser/mobile verification, commit, and verify 100 % spec parity via `/speckit-converge` (`docs/converge-report.md`).

---

## 2. Small-Batch Approval & Verification Rule

To guarantee genuine human ownership of all AI-assisted work (`T2 › 10`, Principle X):

- **Never generate giant unverified batches**: Run `/speckit-implement` on one task or one cohesive user-story batch at a time (see `context/team/implementerings-batches.md`).
- **Approve every batch before committing**: Review the agent's summary of changed files alongside automated test/lint results (`pytest`, `ruff`, `tsc`, `npm test`) and ongoing manual browser/mobile testing (checking `git status` for staged files) to verify:
  1. Strict three-layer downward-only backend imports (`presentation → business → data`, enforced by `test_layer_boundaries.py`).
  2. Exact OpenAPI `3.0.3` parity (`specs/001-bodyshift-mvp/contracts/openapi.yaml`, enforced by `test_openapi_sync.py`) and strict `401` vs. `403` RBAC separation.
  3. Zero GDPR leaks (no private phone numbers anywhere; no colleague wages, sick notes, or private time entries in colleague DTOs, enforced by `test_rbac_gdpr_revocation.py`).
  4. Danish user-facing labels/messages and English code/comments/engineering docs.
  5. Zero real secrets or `.env` files staged in Git.
- **Keep `tasks.md` synchronized**: Mark completed tasks `[X]` only after all relevant automated tests and lint checks pass.
- **Record milestone prompts**: Append curated prompt summaries, model tiers, and reviewed AI architecture decisions to `docs/prompt-log.md`.

---

## 3. Running Docker, Linting & Automated Test Suites

Always rebuild the affected container(s) before executing tests inside Docker so the latest `src/`, `tests/`, and `frontend/src/` files are baked into the image:

```bash
# Start or rebuild the full 4-service stack (db, backend, frontend, swagger-ui)
docker compose up -d --build

# Rebuild only backend and frontend after code edits
docker compose up -d --build backend frontend
```

### Backend Verification (`pytest` & `ruff`)

```bash
# Lint backend source and tests (must report 0 errors)
docker compose exec -T backend ruff check src tests

# Full backend verification suite (architecture, rules, exporters, contract, security & integration)
docker compose exec -T backend pytest -v

# Targeted verification suites (Constitution Principle IX):
docker compose exec -T backend pytest tests/architecture/ -v   # AST 3-layer downward-only import verifier
docker compose exec -T backend pytest tests/unit/rules/ -v     # 9 Danish labour-law, competency & store boundary rules
docker compose exec -T backend pytest tests/unit/exporters/ -v # salary.dk supplement math, UTF-8 BOM CSV & RFC 5545 .ics
docker compose exec -T backend pytest tests/contract/ -v       # 100% OpenAPI 3.0.3 parity against contracts/openapi.yaml
docker compose exec -T backend pytest tests/security/ -v       # 401 vs 403 matrix, GDPR redaction, WS 4401/4403 & 503 outage
docker compose exec -T backend pytest tests/integration/ -v    # End-to-end API + WebSocket workflows across US-01–US-19
```

### Frontend Verification (`tsc`, `vite build`, `npm test`)

```bash
# Build frontend builder stage (runs `tsc --noEmit && vite build`) and execute unit tests
docker build --target builder -t bodyshift-frontend-builder ./frontend
docker run --rm bodyshift-frontend-builder npm test
```

### Local Non-Docker Verification (Optional)

If Python `3.13+` and Node.js `22+` are installed locally:

```bash
# Frontend
cd frontend && npm ci && npm run typecheck && npm run build && npm test

# Backend (requires reachable PostgreSQL 17 via TEST_DATABASE_URL)
cd backend && ruff check src tests && pytest -v
```

---

## 4. Commit Message Conventions

Use Conventional Commits with explicit Spec Kit task ID(s) so every commit traces directly back to `specs/001-bodyshift-mvp/tasks.md`:

```text
<type>(<task-id(s)>): <concise English imperative summary>
```

### Allowed Types
- `feat`: New functional capability or user story (`US-01`–`US-19`)
- `fix`: Bug fix, security remediation, or compliance edge-case fix
- `test`: Adding or expanding unit, contract, security, or integration tests
- `docs`: Documentation (`README.md`, `CONTRIBUTE.md`, `docs/prompt-log.md`, `specs/`)
- `style`: UI/UX polish, CSS/Tailwind tokens, accessibility or layout refinements
- `refactor`: Internal restructuring without changing external behaviour
- `chore`: Docker, build config, tooling, or repository hygiene

### Examples

```text
feat(T047-T050): implement 7-rule Danish labour-law and competency compliance engine
feat(T111-T117): add manager time control, supplement math, and salary.dk CSV export
test(T134-T135): enforce OpenAPI 3.0.3 parity and complete 401/403/GDPR security matrix
feat(T128-T133): add shift checklists, template editor, and cross-day handover notes
docs(T136-T140): finalize README, CONTRIBUTE, UI/WCAG polish, E2E check, and converge report
```

---

## 5. Gemini 4 Model-Selection Guide (`Principle X`)

BodyShift applies deliberate model tiering matched to task complexity and risk:

| Model | Best Used For | Why |
| --- | --- | --- |
| **Gemini 4 Carbon** | Project constitution (`/speckit-constitution`), system architecture & data modelling (`/speckit-plan`), subtle multi-constraint rule-engine debugging, and cross-codebase architectural reasoning | Maximises strategic trade-off analysis and architectural consistency on high-impact decisions. |
| **Gemini 4 Neon** | Feature specifications (`/speckit-specify`), clarifications (`/speckit-clarify`), task decomposition (`/speckit-tasks`), core business services, RBAC/GDPR security suites, complex full-stack batches, UI/WCAG audits, and final `/speckit-converge` verification | Balances deep reasoning across multiple files with disciplined execution of complex backend + frontend features and tests. |
| **Gemini 4 Hydrogen** | Well-scoped routine CRUD endpoints, isolated UI components, seed-data adjustments, targeted copy fixes, and routine documentation updates | Fast iteration with low latency once architecture, schemas, and contracts are already locked in. |

Always log significant model choices, rejected AI proposals, and human review outcomes in [docs/prompt-log.md](./docs/prompt-log.md).
