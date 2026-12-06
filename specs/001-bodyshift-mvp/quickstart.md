# Quickstart & End-to-End Validation Guide: BodyShift MVP

**Feature**: `001-bodyshift-mvp`  
**Date**: 2026-11-30  
**Related Artefacts**: [plan.md](./plan.md) · [data-model.md](./data-model.md) · [contracts/openapi.yaml](./contracts/openapi.yaml) · [contracts/realtime-and-external-interfaces.md](./contracts/realtime-and-external-interfaces.md)

This guide defines how any team member or examiner can start the complete BodyShift stack from a fresh Git clone with a single command and verify all core requirements (`US-01`–`US-19`), security gates (`401` vs. `403`, GDPR), external boundaries (`.ics`, `salary.dk` CSV, Web Push), and persistence.

---

## 1. Prerequisites

- **Docker Desktop** (or Docker Engine + Docker Compose v2)
- **Git**
- Optional (for local non-Docker test runs): Python `3.13+` (`uv` / `venv`) and Node.js `22+`
- Optional (for smartphone HTTPS Web Push demo over internet): `cloudflared` (`OQ-4`)

---

## 2. One-Command Startup (`T1`, `T2 › 8`, Principle VIII)

From a fresh clone of the repository:

```powershell
git clone <repo-url>
cd ITAR-3.-semester-eksamensopgave---The-Body-Shop
docker compose up --build
```

No manual `.env` creation, database migration command, or seed script execution is required:
1. `db` (`postgres:17-alpine`) initialises the `bodyshift_pgdata` named volume and passes its `pg_isready` healthcheck.
2. `backend` waits for `db` (`service_healthy`), applies the idempotent schema (`data-model.md`), seeds **The Body Shop – Frederiksberg Centret** demo accounts and schedules if empty, and provisions ephemeral local VAPID keys if unset.
3. `frontend` (Nginx) serves the mobile-first React/TypeScript/Tailwind PWA and reverse-proxies `/api/v1/*` and `/ws` on **`http://localhost:8080`**.
4. `swagger-ui` serves the interactive OpenAPI 3.0.3 documentation on **`http://localhost:8081`**.

### Seeded Demo Accounts (Local Development Only)

| Role | Name | Email | Persona / Competencies |
|---|---|---|---|
| `BUTIKSCHEF` | Anna Jacobsen | `anna@bodyshift.dk` | Remote Store Owner (`37.0t`) · *Åbne-/lukkeansvarlig*, *Erfaren* |
| `BUTIKSMEDARBEJDER` | Maja Sørensen | `maja@bodyshift.dk` | Full-time (`37.0t`) · *Åbne-/lukkeansvarlig*, *Erfaren* |
| `BUTIKSMEDARBEJDER` | Camilla Lind | `camilla@bodyshift.dk` | Full-time (`37.0t`) · *Åbne-/lukkeansvarlig*, *Erfaren* |
| `BUTIKSMEDARBEJDER` | Jasmina El-Khoury | `jasmina@bodyshift.dk` | Store Informant (`20.0t`) · *Åbne-/lukkeansvarlig*, *Erfaren* |
| `BUTIKSMEDARBEJDER` | Emilie Krogh | `emilie@bodyshift.dk` | Part-time (`20.0t`) · *Åbne-/lukkeansvarlig*, *Erfaren* |
| `BUTIKSMEDARBEJDER` | Freja Lindholm | `freja@bodyshift.dk` | Persona 1 (Part-time CBS student, `15.0t`) · *Erfaren* |
| `BUTIKSMEDARBEJDER` | Laura Bjerre | `laura@bodyshift.dk` | Part-time (`15.0t`) · *Erfaren* |
| `BUTIKSMEDARBEJDER` | Nadia Vestergaard | `nadia@bodyshift.dk` | Part-time (`15.0t`) · *Erfaren* |
| `BUTIKSMEDARBEJDER` | Sofie Nørgaard | `sofie@bodyshift.dk` | Part-time (`12.0t`) · *Nyansat* (tests supervision & keyholder rules) |

*(Local dev password is defined in `.env.example` / `README.md` and never reused in production.)*

---

## 3. Automated Test Suite Execution (`Principle IX`)

```powershell
# Run full backend verification suite inside the running backend container:
docker compose exec backend pytest -v

# Run targeted verification suites:
docker compose exec backend pytest tests/architecture/ -v   # Strict 3-layer downward dependency AST check
docker compose exec backend pytest tests/unit/rules/ -v     # Danish labour-law (11h, 6d, 48h/17w, >=6h break) & competencies
docker compose exec backend pytest tests/contract/ -v       # OpenAPI 3.0.3 schema parity & status codes
docker compose exec backend pytest tests/security/ -v       # 401 vs 403 RBAC matrix, GDPR field redaction & instant revocation
```

---

## 4. End-to-End Functional Validation Scenarios

### Scenario A — Access Control, GDPR Privacy & Immediate Offboarding (`E1`: `US-01`, `US-02`)
1. Sign in at `http://localhost:8080` as `anna@bodyshift.dk` (*Butikschef*) and create a new employee profile with *Nyansat* competency (`POST /api/v1/employees`). Verify a one-time temporary password is shown once and zero phone number fields exist.
2. Open an incognito window, sign in as the new employee, and confirm the app requires choosing a new personal password before accessing store views (`FR-002`).
3. Inspect `/api/v1/employees` and *Vagtoversigt* as `freja@bodyshift.dk`: confirm colleagues' hourly wages and private contact details are absent (`0` leaks), and calling `POST /api/v1/employees` returns `403 Forbidden` (whereas calling without a cookie returns `401 Unauthorized`).
4. As Anna, click *Deaktivér profil* on the test employee while their incognito window has an open WebSocket connection and a `.ics` link: confirm the incognito session is terminated immediately (`401`), the `.ics` URL returns `404`, and historical shifts remain intact.

### Scenario B — Remote Draft Planning, Labour-Law Engine & Calendar Sync (`E2`: `US-03`–`US-09`)
1. Open a planning period with a future deadline as Anna (`US-03`), then submit CBS exam unavailability as Freja on mobile viewport (`375×812` / `390×844`).
2. In the *Kladde* planner (`US-04`), confirm Freja cannot see the draft schedule. Create a shift violating **11-hour rest** (e.g., closing shift ending `19:00` followed by `05:30` inventory shift) or assign *Nyansat* Sofie alone (`US-05`): verify immediate Danish rule warnings (`< 2s`) and blocked save/publish (`409 Conflict`).
3. Test an emergency override as Anna with a written justification and verify an immutable row is recorded in `compliance_overrides`.
4. Publish the schedule (`US-06`), verify real-time push notification delivery, and fetch Freja's `.ics` subscription URL (`GET /api/v1/calendar/{token}.ics`) to confirm RFC 5545 `VEVENT` output (`US-07`).

### Scenario C — Pre-Validated Shift Swap, Contextual Shift Chat & Sick Coverage (`E3` & `E4`: `US-10`–`US-16`)
1. As Freja on mobile, open a published shift's contextual chat thread (`US-14`), post a message, and post the shift to *Ledige vagter* (`US-10`).
2. Confirm *Nyansat* Sofie cannot claim an *Åbne-/lukkeansvarlig*-required shift, whereas *Jasmina* sees and clicks *"Overtag"* directly in the shift chat (`AFVENTER_CHEF`).
3. As Anna, approve with one click (`US-11`): confirm the schedule updates for everyone simultaneously, Freja's `.ics` feed emits `STATUS:CANCELLED` for that `UID`, and Jasmina's `.ics` feed includes the newly assigned shift.
4. Report acute sickness on a shift as Freja (`US-12`), approve it as Anna (automatically releasing the shift as `"Ledig grundet Sygdom"`, `US-13`), and verify urgent alerts target only free, qualified, rule-compliant staff.

### Scenario D — Statutory Time Tracking & `salary.dk` CSV Export (`E5`: `US-18`, `US-19`)
1. Clock in as Freja (`POST /api/v1/time-entries/clock-in`) and verify a second clock-in attempt returns `409 Conflict`.
2. Submit a `+30 min` overtime deviation with comment *"Travlhed ved lukketid"*, confirm `GET /api/v1/payroll/export?period=YYYY-MM` as Anna hard-blocks export (`409 Conflict`) while the entry is `AFVENTER_GODKENDELSE`.
3. Approve the deviation in Anna's time-control view (`US-19`), re-run *Eksportér til salary.dk*, and verify a UTF-8 BOM `;`-delimited CSV with Danish headers and `,` decimals downloads in `< 3 seconds`.

---

## 5. Smartphone HTTPS & Web Push Demonstration (`OQ-4`)

On `http://localhost:8080`, desktop Chrome/Edge/Firefox supports PWA installation and W3C Web Push natively. To demonstrate installable PWA + native OS notification pop-ups on a physical iOS (`16.4+`) or Android smartphone:

```powershell
# Expose Nginx port 8080 over an ephemeral trusted HTTPS origin:
cloudflared tunnel --url http://localhost:8080
```

Open the printed `https://<subdomain>.trycloudflare.com` URL on the smartphone, tap **Add to Home Screen** (*Føj til hjemmeskærm*), sign in as `freja@bodyshift.dk`, grant notification permission, close the app, and publish a schedule or announcement as Anna to observe the native OS pop-up notification.

---

## 6. Persistence, Backup/Restore & Unreliable Network Check (`T2 › 7, 8`)

```powershell
# 1. Verify persistence across full container shutdown:
docker compose down
docker compose up -d
# -> Confirm created employees, published shifts, and chat messages are still present.

# 2. Backup & Restore verification:
docker compose exec -T db pg_dump -U bodyshift -d bodyshift -Fc > bodyshift_backup.dump
docker compose exec -T db pg_restore -U bodyshift -d bodyshift --clean --if-exists < bodyshift_backup.dump

# 3. Unreliable network / DB outage simulation:
docker compose stop db
# -> Trigger an action in the browser: verify HTTP 503 surfaces a clear Danish warning banner without wiping unsaved form input.
docker compose start db
```
