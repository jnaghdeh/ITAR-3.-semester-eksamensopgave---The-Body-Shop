# BodyShift — Unified Shift Scheduling, Swap, Chat & Time-Tracking Platform

**BodyShift** is an internal, GDPR-compliant shift scheduling, Danish labour-law validation, real-time shift-swap/chat, and statutory time-tracking platform built for **The Body Shop – Frederiksberg Centret**. It replaces the backroom paper calendar and private WhatsApp group with a single PostgreSQL-backed Single Source of Truth (`SSOT`) serving both **Butikschef** (remote store manager) and **Butiksmedarbejder** (floor staff, 18+) across all 19 Danish user stories (`US-01`–`US-19`, Waves 1–3).

- **Web App (PWA)**: `http://localhost:8080`
- **Interactive OpenAPI 3.0.3 Docs (Swagger UI)**: `http://localhost:8081`
- **Contributing Guide**: [CONTRIBUTE.md](./CONTRIBUTE.md)
- **Prompt Log & AI Governance**: [docs/prompt-log.md](./docs/prompt-log.md)
- **Final Verification Audit**: [docs/converge-report.md](./docs/converge-report.md)

---

## 1. One-Command Startup (`docker compose up --build`)

### Prerequisites
- **Docker Desktop** (or Docker Engine + Docker Compose v2)
- **Git**
- Optional (smartphone HTTPS Web Push demo): [`cloudflared`](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/)

### Launch from a Fresh Clone

```bash
git clone <repo-url>
cd ITAR-3.-semester-eksamensopgave---The-Body-Shop
docker compose up --build
```

No manual `.env` creation, database migration command, or seed script is required:
1. **`db` (`postgres:17-alpine`)** initialises the named Docker volume `bodyshift_pgdata` and passes its `pg_isready` healthcheck.
2. **`backend` (`python:3.13-slim`)** waits for `db` (`condition: service_healthy`), applies the idempotent 31-table schema (`backend/src/bodyshift/data/sql/001_schema.sql`), seeds the Frederiksberg Centret demo store when empty, and auto-generates an ephemeral local VAPID ECDSA P-256 keypair in `store_settings` if unset.
3. **`frontend` (`node:22-alpine` → `nginx:1.27-alpine`)** serves the mobile-first Danish React/TypeScript/Tailwind PWA and reverse-proxies `/api/v1/*` and `/ws` on **`http://localhost:8080`**.
4. **`swagger-ui`** serves the canonical OpenAPI `3.0.3` contract (`specs/001-bodyshift-mvp/contracts/openapi.yaml`) on **`http://localhost:8081`**.

### Seeded Demo Credentials (Local Development Only)

> **Security notice**: Local development password is `BodyShiftDev2026!` (configured via `SEED_DEV_PASSWORD` in `.env.example` / `docker-compose.yml`). Never reuse local dev passwords in production; leave `SEED_DEV_PASSWORD=` empty in production to disable automatic demo seeding.

| Role | Name | Email | Competencies & Contract |
| --- | --- | --- | --- |
| `BUTIKSCHEF` | Anna Jacobsen | `anna@bodyshift.dk` | *Åbne-/lukkeansvarlig*, *Erfaren* · `37.0t` · Remote Store Owner |
| `BUTIKSMEDARBEJDER` | Maja Sørensen | `maja@bodyshift.dk` | *Åbne-/lukkeansvarlig*, *Erfaren* · `37.0t` · Full-time |
| `BUTIKSMEDARBEJDER` | Camilla Lind | `camilla@bodyshift.dk` | *Åbne-/lukkeansvarlig*, *Erfaren* · `37.0t` · Full-time |
| `BUTIKSMEDARBEJDER` | Jasmina El-Khoury | `jasmina@bodyshift.dk` | *Åbne-/lukkeansvarlig*, *Erfaren* · `20.0t` · Senior Part-time |
| `BUTIKSMEDARBEJDER` | Emilie Krogh | `emilie@bodyshift.dk` | *Åbne-/lukkeansvarlig*, *Erfaren* · `20.0t` · Part-time |
| `BUTIKSMEDARBEJDER` | Freja Lindholm | `freja@bodyshift.dk` | *Erfaren* · `15.0t` · Part-time CBS Student |
| `BUTIKSMEDARBEJDER` | Laura Bjerre | `laura@bodyshift.dk` | *Erfaren* · `15.0t` · Part-time |
| `BUTIKSMEDARBEJDER` | Nadia Vestergaard | `nadia@bodyshift.dk` | *Erfaren* · `15.0t` · Part-time |
| `BUTIKSMEDARBEJDER` | Sofie Nørgaard | `sofie@bodyshift.dk` | *Nyansat* · `12.0t` — verifies supervision & keyholder rules |

---

## 2. System Architecture

BodyShift enforces a **strict three-layer downward-only backend** (`presentation → business → data`, continuously verified by AST boundary tests in `backend/tests/architecture/test_layer_boundaries.py`), a single PostgreSQL 17 `SSOT`, and a single-origin Nginx reverse proxy on `:8080` so `HttpOnly; SameSite=Lax` session cookies authenticate both REST (`/api/v1/*`) and WebSocket (`/ws`) traffic cleanly. Only ports `8080` and `8081` are published to the host; PostgreSQL (`5432`) and Uvicorn (`8000`) remain isolated inside the `bodyshift_internal` Docker bridge network.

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
        Swagger["swagger-ui container (:8081 -> :8080)<br/>Serves contracts/openapi.yaml (62 paths / 82 ops)"]

        subgraph Backend["backend container: Python 3.13 + FastAPI / Uvicorn (:8000 internal)"]
            direction TB
            Pres["1. Presentation Layer (bodyshift.presentation)<br/>17 REST Routers (/api/v1) · WebSocket (/ws) · Pydantic DTOs · 401/403 RBAC"]
            Biz["2. Business Layer (bodyshift.business)<br/>17 Use-Case Services · 9-Rule Danish Labour-Law, Competency & Store Engine<br/>Supplement/CSV Builder · RFC 5545 .ics Builder · Quiet-Mode Notification Service"]
            Data["3. Data Layer (bodyshift.data)<br/>UnitOfWork TX · 13 Parameterised psycopg Repositories · W3C Web Push Gateway · Schema/Seed Bootstrap"]
            Pres --> Biz
            Biz --> Data
        end

        DB[("db container: PostgreSQL 17 (:5432 internal · pg_isready)<br/>SSOT (31 tables in total) + Named Volume (bodyshift_pgdata)")]
        Data -->|"TCP :5432 · depends_on: db (service_healthy)"| DB
    end

    EmpMobile <-->|"HTTP(S) / REST + WS(S) (HttpOnly Cookie · TLS 1.3 in prod)"| Nginx
    MgrDesktop <-->|"HTTP(S) / REST + WS(S) (HttpOnly Cookie · TLS 1.3 in prod)"| Nginx
    DevBrowser -.->|"API Documentation (HTTP :8081)"| Swagger
    ExtCal -->|"GET /api/v1/calendar/{token}.ics"| Nginx
    MgrDesktop -.->|"Downloads CSV -> Uploads"| SalaryDK
    Nginx -->|"Internal proxy (/api, /ws) · depends_on: backend"| Pres
    Data -->|"Encrypted VAPID Push (RFC 8292)"| PushSvc
    PushSvc -.->|"OS Pop-up Alert"| EmpMobile
```

---

## 3. End-to-End Request Trace

**Traced action**: *Butikschef* Anna clicks **"Godkend"** on a colleague-accepted shift swap (`US-11`):

1. **Browser (PWA — `frontend/src/pages/LedigeVagterOgByttePage.tsx` & `api/client.ts`)**: Sends `POST /api/v1/swap-requests/{swap_id}/manager-decision` with `credentials: "include"` (`bodyshift_session` `HttpOnly` cookie) and JSON body `{"decision": "GODKEND"}` to `:8080`.
2. **Nginx (`frontend/nginx.conf`)**: Matches `location /api/` and reverse-proxies the request over `bodyshift_internal` to `http://backend:8000/api/v1/swap-requests/{swap_id}/manager-decision`, preserving `Host` and `X-Forwarded-Proto`.
3. **Layer 1 — Presentation (`presentation/api/routes/swaps.py` & `presentation/deps.py`)**:
   - Validates JSON payload with Pydantic v2 `SwapDecisionRequest` (`extra="forbid"`).
   - Executes two-stage RBAC: `get_current_user` hashes the session cookie (`SHA-256`) and validates an active session & `is_active = TRUE` (`401` on failure), `require_active_password` enforces first-login password change (`403 PASSWORD_CHANGE_REQUIRED`), and `require_manager` enforces `role == "BUTIKSCHEF"` (`403 FORBIDDEN_ROLE`).
   - Delegates to `SwapService.decide_swap(...)`.
4. **Layer 2 — Business (`business/services/swap_service.py` & `business/rules/engine.py`)**:
   - Opens an ACID `UnitOfWork` transaction and loads the swap request, locked target shift, store opening hours, employee competencies, absences, and 17-week shift/time-entry window.
   - Re-evaluates all 9 Danish labour-law, competency & store rules (`REST_11H`, `WEEKLY_DAY_OFF`, `MAX_48H_AVG`, `MANDATORY_BREAK_6H`, `SHIFT_CONFLICT`, `KEYHOLDER_COVERAGE`, `NYANSAT_SUPERVISION`, `MIN_STAFFING_2`, `SHIFT_TYPE_HOURS`). Any unresolved violation raises `ComplianceViolationError` (mapped to `409 Conflict` with structured Danish `ComplianceWarning` items unless a valid written `OverrideInput` is provided).
5. **Layer 3 — Data (`data/repositories/swap_repo.py`, `schedule_repo.py`, `notification_repo.py`) & PostgreSQL 17**:
   - Acquires a row lock (`SELECT ... FOR UPDATE`) on the shift to prevent concurrent double-approval, reassigns `shifts.employee_id`, increments `shifts.version` (RFC 5545 `SEQUENCE`), resets `open_status = 'NONE'`, writes a `shift_assignment_tombstones` row (`STATUS:CANCELLED` for the former employee's `.ics` feed), marks `swap_requests.status = 'GODKENDT'`, cancels competing pending swaps (`ANNULLERET`), persists Danish `notifications`, and executes `COMMIT`.
6. **Post-Commit Real-Time Broadcast & HTTP Response**:
   - `NotificationService` emits `swap.updated`, `shift.updated`, and `notification.created` over active WebSockets (`ConnectionManager`), evaluates server-side quiet-mode rules (`FR-027`), and delegates outbound encrypted W3C Web Push HTTP delivery downward to Layer 3 (`data/webpush_gateway.py`).
   - Presentation serialises `SwapRequestRead` as `200 OK` JSON back through Nginx to Anna's browser (`< 2s` end-to-end).

---

## 4. Key Capabilities Implemented (`US-01`–`US-19`)

| Wave | Scope | Highlights |
| --- | --- | --- |
| **Wave 1A** | `US-01`–`US-07` | Employee lifecycle & instant revocation (`HttpOnly` sessions, WS `4401`, `.ics` `404`, zero phone numbers), planning periods & unavailability deadlines (*Fraværsanmodning*), draft planner (`Dag`/`Uge`/`Måned`) with 3 gap types & animated auto-fill, 9-rule Danish labour-law, competency & store engine + logged emergency override, SSOT publishing with `< 4 week` confirmations, streamlined mobile *"Min vagtplan"* (with today-only inline clock-in/out), GDPR-safe *"Vagtoversigt"* (staff-first filter + clickable detail modal), and RFC 5545 `.ics` sync with token rotation. |
| **Wave 1B** | `US-10`–`US-16` | Pre-validated 1-to-1 swaps, handovers & *Ledige vagter*, 1-click manager approval, acute sick leave (`AFVENTER_CHEF` + 15-min undo) & 1-click *"Ledig grundet Sygdom"* release, contextual shift chat with inline *"Overtag"*, operations announcement board with explicit read receipts, 1-to-1/group WebSocket chat, and user-controlled quiet-mode W3C Web Push (VAPID). |
| **Wave 1C** | `US-18`–`US-19` | Active clock-in/out (`±5 min` auto-approval, single open clock-in lock), deviation requests & audit logs, manager time control with minute-by-minute Copenhagen supplement calculation (`+29`/`+52`/`+58 kr./t`), hard-blocked `salary.dk` UTF-8 BOM CSV export with frozen `payroll_exports` snapshots, OpenAPI 3.0.3 parity & full RBAC/GDPR/503 security suites. |
| **Wave 2** | `US-08`–`US-09` | Reusable 1/2/4-week shift templates (`merge`/`replace`), live employee norm-hours & estimated wage-cost tracker (including supplements), and consolidated team absence calendar highlighting keyholder overlaps with shift-unassignment conflict confirmation. |
| **Wave 3** | `US-17` | Manager-editable shift-type checklists, live completion progress visible to *Butikschef* (non-blocking for clock-out), and timestamped handover notes spanning the same business day plus the next open business day (skipping closed weekdays & Danish public holidays). |
| **Auto-Scheduler & QA (`Batches 27–35`)** | `FR-033`, `T141`–`T182` | Deterministic draft *"Auto-udfyld kladde"* solver, `MIN_STAFFING_2` & `SHIFT_TYPE_HOURS` rules, same-day split-shift `REST_11H` & visual *Vagtoversigt* merge, light/dark theme, live nav action badges, auto-released sick shifts, mobile Web Push device binding & *"Markér alt som læst"*, think-aloud usability refinements (`Batch 35`), and full 9-user December demo seed. |

---

## 5. Smartphone HTTPS & Web Push Demo (`cloudflared`)

Desktop browsers on `http://localhost:8080` treat `localhost` as a W3C Secure Context, so PWA installation and Web Push work locally out of the box. To demonstrate installable PWA + native OS push notifications on a physical iOS (`16.4+`) or Android smartphone:

```bash
# In a separate terminal while `docker compose up` is running:
cloudflared tunnel --url http://localhost:8080
```

1. Open the generated `https://<random>.trycloudflare.com` URL on the smartphone.
2. Tap **Add to Home Screen** (*Føj til hjemmeskærm*) — required on iOS Safari for Web Push.
3. Launch BodyShift from the home screen, sign in as `freja@bodyshift.dk`, open **Indstillinger**, and tap **Aktivér enhedsnotifikationer** to subscribe with the server VAPID public key.
4. Close/background the app and publish a schedule or announcement as Anna on desktop to see the native OS push notification pop up.

---

## 6. PostgreSQL Persistence, Backup & Restore Procedure

All application data resides in PostgreSQL 17 on the named Docker volume **`bodyshift_pgdata`**, preserving state across `docker compose down` / `docker compose up -d`.

### Create a Compressed Backup (`pg_dump`)

```bash
docker compose exec -T db pg_dump -U bodyshift -d bodyshift -Fc > bodyshift_backup_$(date +%Y%m%d_%H%M%S).dump
```

### Restore a Backup (`pg_restore`)

```bash
# Stop backend briefly to avoid active connections holding locks during restore (optional in dev):
docker compose stop backend
docker compose exec -T db pg_restore -U bodyshift -d bodyshift --clean --if-exists < bodyshift_backup.dump
docker compose start backend
```

### Verify Outage Resilience (`503 Service Unavailable`)

```bash
docker compose stop db
# Trigger an API call in the browser -> Danish outage banner appears, unsaved form input is preserved.
docker compose start db
# Next successful request automatically clears the outage banner.
```

---

## 7. Secret-Leak Incident & Rotation Runbook

BodyShift commits **zero real secrets** to Git (`.env` is gitignored; `.env.example` holds documented local-dev placeholders only). If a production secret (`POSTGRES_PASSWORD`, `VAPID_PRIVATE_KEY`, session cookie, or `.ics` calendar URL) is exposed or suspected leaked:

1. **Contain immediately**:
   - Rotate `POSTGRES_PASSWORD` in your production secret manager and update the PostgreSQL role (`ALTER USER bodyshift WITH PASSWORD '<new-secret>';`).
   - Rotate `VAPID_PUBLIC_KEY` and `VAPID_PRIVATE_KEY` in secret storage (and update `store_settings` if stored in DB); clients will automatically re-subscribe on next visit.
2. **Invalidate active credentials in PostgreSQL**:
   ```sql
   -- Immediately terminate all active HTTP & WebSocket sessions:
   TRUNCATE TABLE sessions;

   -- Optional: if calendar URLs were exposed, invalidate all .ics tokens so staff generate fresh URLs:
   UPDATE employees SET calendar_token = NULL;
   ```
3. **Redeploy & force reconnect**:
   - Restart `backend` (`docker compose up -d --force-recreate backend`) so in-memory WebSocket connections drop and all clients re-authenticate under the rotated credentials.
4. **Audit & verify**:
   - Inspect immutable audit tables (`compliance_overrides`, `time_entry_audit_logs`, `payroll_exports`) and container access logs for unauthorised actions during the exposure window.
   - If a secret was accidentally committed to Git, treat it as permanently compromised even after rewriting Git history (`git filter-repo`), rotate the secret first, and verify `git log -S` is clean before pushing.

---

## 8. Running Tests & Quality Gates

```bash
# Full backend test suite (architecture, rules, exporters, OpenAPI contract, integration, security)
docker compose exec -T backend pytest -v

# Backend linter
docker compose exec -T backend ruff check src tests

# Frontend typecheck, production bundle & unit tests
docker build --target builder -t bodyshift-frontend-builder ./frontend
docker run --rm bodyshift-frontend-builder npm test
```

See [CONTRIBUTE.md](./CONTRIBUTE.md) for the complete Spec Kit workflow, commit conventions, and targeted test commands.
