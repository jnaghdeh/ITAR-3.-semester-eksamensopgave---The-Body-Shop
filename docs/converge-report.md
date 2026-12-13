# BodyShift Final Convergence & Verification Audit Report (`D8`)

**Feature**: `001-bodyshift-mvp` — BodyShift (*The Body Shop – Frederiksberg Centret*)  
**Audit Date**: 2026-12-13 (re-verified after Layer 3 `webpush_gateway.py` architecture hardening & TO-BE diagram sync)  
**Audited Against**: [constitution.md](../.specify/memory/constitution.md) (v1.3.0) · [spec.md](../specs/001-bodyshift-mvp/spec.md) (`US-01`–`US-19`, `FR-001`–`FR-033`, `SC-001`–`SC-008`) · [plan.md](../specs/001-bodyshift-mvp/plan.md) · [data-model.md](../specs/001-bodyshift-mvp/data-model.md) · [openapi.yaml](../specs/001-bodyshift-mvp/contracts/openapi.yaml) · [realtime-and-external-interfaces.md](../specs/001-bodyshift-mvp/contracts/realtime-and-external-interfaces.md) · [tasks.md](../specs/001-bodyshift-mvp/tasks.md) (`T001`–`T182`) · [quickstart.md](../specs/001-bodyshift-mvp/quickstart.md)  
**Overall Verdict**: **CONVERGED — 182 / 182 tasks complete (`100 %`), 0 open gaps, 0 test failures (`242` backend + `56` frontend passed), 0 lint/type errors.**

---

## 1. Executive Summary

Every task in `specs/001-bodyshift-mvp/tasks.md` (`T001`–`T182` across **Phases 1–31** / **Batches 1–35**) has been implemented and independently verified against live PostgreSQL 17 and Docker Compose containers:

- **Phases 1–2 (`T001`–`T021`)**: 3-layer Python 3.13 / FastAPI skeleton, 31-table idempotent PostgreSQL 17 `SSOT` schema & store seed, cookie-authenticated `/ws` gateway, AST layer-boundary verifier, and React 19 / TypeScript / Tailwind Danish PWA shell behind Nginx.
- **Wave 1A (`US-01`–`US-07`, `T022`–`T066`)**: Role-based access & GDPR-safe profiles, mandatory first-login password change, unavailability deadlines (*Fraværsanmodning*), remote draft planning (`Dag`/`Uge`/`Måned`) with 3 staffing-gap categories, authoritative Danish labour-law & competency engine with immutable emergency overrides, 1-click `SSOT` publishing with `< 4 week` confirmations, streamlined mobile *"Min vagtplan"*, *"Vagtoversigt"*, and revocable RFC 5545 `.ics` sync.
- **Wave 1B (`US-10`–`US-16`, `T067`–`T104`)**: Pre-validated 1-to-1 swaps, handovers & *Ledige vagter*, 1-click manager approval with atomic `.ics` tombstones, acute sickness reporting (`AFVENTER_CHEF` + 15-min undo) with automatic *"Ledig grundet Sygdom"* release, contextual shift chat with inline *"Overtag"*, operations announcement board with explicit read receipts, real-time 1-to-1/group WebSocket chat, and quiet-mode W3C Web Push (VAPID).
- **Wave 1C (`US-18`–`US-19`, `T105`–`T117`)**: Active clock-in/out (`±5 min` auto-approval, single open clock-in DB lock), deviation requests & immutable audit snapshots, manager time control with minute-by-minute Copenhagen supplement slicing (`+29`/`+52`/`+58 kr./t`), and hard-blocked `salary.dk` UTF-8 BOM `;`-delimited CSV export with frozen `payroll_exports` snapshots.
- **Wave 2 (`US-08`–`US-09`, `T118`–`T127`)**: Reusable 1/2/4-week shift templates (`merge`/`replace`), live employee norm-hours & estimated wage-cost tracker, and consolidated read-only *Fraværskalender* highlighting keyholder overlaps alongside shift-unassignment conflict confirmation.
- **Wave 3 & Phase 22 (`US-17`, `T128`–`T140`)**: Manager-editable shift-type checklists, non-blocking completion tracking, cross-business-day handover notes, OpenAPI `3.0.3` parity gate, full `401`/`403`/GDPR/revocation/`503` security suite, 19-principle UI/WCAG polish, and exam deliverables (`D2`, `D3`, `D8`, `D9`).
- **Post-Verification Walkthrough, Auto-Scheduler & Usability-Test Refinements (`Phases 23–31`, `T141`–`T182`)**: Deactivated-employee reactivation/deletion/email release (`FR-003`), `MIN_STAFFING_2` & `SHIFT_TYPE_HOURS` rules (`FR-011.8`–`FR-011.9`), deterministic *"Auto-udfyld kladde"* solver (`FR-033`), light/dark OKLCH theme & contrast hardening, chat read/delivery receipts (`chat.read`) & red pending-action badges, mobile Web Push per-user subscription binding & test-push diagnostics, same-day split/consecutive shift support (`REST_11H`) with visual merging in *Vagtoversigt*, full 9-account December store seeding, and empirical think-aloud usability improvements (`Batch 35`).

Zero `missing`, `partial`, `contradicts`, or `unrequested` gaps remain against `spec.md`, `plan.md`, `tasks.md`, or `constitution.md`; `tasks.md` was left byte-for-byte unchanged (`0` follow-up tasks appended).

---

## 2. User Story & MoSCoW Wave Coverage Matrix (`US-01`–`US-19` & `FR-033`)

| Wave | Story / Req | Danish Capability Summary | Status | Primary Automated Verification |
| --- | --- | --- | --- | --- |
| Wave 1A | `US-01` | Administrere medarbejderprofiler, normtimer, kompetencer, deaktivering, genaktivering & slet/frigiv e-mail | **VERIFIED** | `test_auth_employees.py`, `test_batch27_post_verification.py`, `test_rbac_gdpr_revocation.py` |
| Wave 1A | `US-02` | Sikker adgang til egen arbejdsprofil uden private telefonnumre + Lyst/Mørkt tema | **VERIFIED** | `test_auth_employees.py`, `test_rbac_gdpr_revocation.py`, `batch27.test.mjs`, `batch35.test.mjs` |
| Wave 1A | `US-03` | Indmelde utilgængelighed og ferieønsker under *Fraværsanmodning* inden deadline | **VERIFIED** | `test_planning_schedules.py`, `test_batch27_post_verification.py`, `batch31.test.mjs` |
| Wave 1A | `US-04` | Udarbejde vagtplankladde (dag/uge/måned) m. 3 typer bemandingshuller & fjernstyring | **VERIFIED** | `test_planning_schedules.py`, `test_danish_holidays.py`, `batch29.test.mjs` |
| Wave 1A | `US-05` | Realtidskontrol af alle 9 arbejdstids- og kompetenceregler m. logget nød-override | **VERIFIED** | `tests/unit/rules/` (`test_labour_law.py`, `test_competencies.py`, `test_engine.py`), `test_planning_schedules.py` |
| Wave 1A | `US-06` | Udgive vagtplan som én fælles sandhedskilde (`SSOT`) m. ændringsnotifikationer & `< 4 ugers` accept | **VERIFIED** | `test_planning_schedules.py` |
| Wave 1A | `US-07` | Slanket *"Min vagtplan"* m. direkte stempel, *"Vagtoversigt"* m. detalje-modal & `.ics`-synk | **VERIFIED** | `test_ics_builder.py`, `test_planning_schedules.py`, `batch34.test.mjs`, `batch35.test.mjs` |
| Wave 1B | `US-10` | Forhåndsvaliderede vagtbytter, overdragelser og *Ledige vagter* m. live statussporing | **VERIFIED** | `test_swaps_sick.py`, `test_batch27_post_verification.py`, `batch28.test.mjs`, `batch35.test.mjs` |
| Wave 1B | `US-11` | 1-kliks chef-godkendelse/afvisning af vagtbytter m. atomisk vagtopdatering & `.ics`-tombstones | **VERIFIED** | `test_swaps_sick.py`, `batch29.test.mjs` |
| Wave 1B | `US-12` | Akut sygemelding (`AFVENTER_CHEF`), chef-godkendelse og 15-minutters fortrydelsesfrist | **VERIFIED** | `test_swaps_sick.py`, `batch31.test.mjs`, `batch35.test.mjs` |
| Wave 1B | `US-13` | Automatisk frigivelse af godkendt sygevagt som *"Ledig grundet Sygdom"* til kvalificerede kolleger | **VERIFIED** | `test_swaps_sick.py`, `batch31.test.mjs` |
| Wave 1B | `US-14` | Kontekstbaseret vagtchat knyttet til enkelvagter m. læsebeskyttet arkiv og direkte *"Overtag"* | **VERIFIED** | `test_chat_announcements_notifications.py` |
| Wave 1B | `US-15` | Dedikeret *Opslagstavle* til officielle driftsbeskeder m. målgruppe og læsekvitteringer | **VERIFIED** | `test_chat_announcements_notifications.py`, `batch29.test.mjs` |
| Wave 1B | `US-16` | Intern 1-til-1- og gruppechat (*Leveret*/*Læst*), brugerstyret fritidsro og pr.-bruger Web Push | **VERIFIED** | `test_chat_announcements_notifications.py`, `batch28.test.mjs`–`batch34.test.mjs` |
| Wave 1C | `US-18` | Aktiv ind-/udstempling bundet til dagens vagt, ±5 min auto-godkendelse og afvigelser | **VERIFIED** | `test_time_payroll.py`, `batch29.test.mjs`, `batch35.test.mjs` |
| Wave 1C | `US-19` | Datogrupperet *Lønkontrol*, tillægsberegning og `salary.dk` UTF-8 BOM CSV-eksport | **VERIFIED** | `test_salary_csv.py`, `test_time_payroll.py`, `batch31.test.mjs`, `batch32.test.mjs`, `batch35.test.mjs` |
| Wave 2 | `US-08` | 1/2/4-ugers vagtskabeloner (`merge`/`replace`) samt live normtimer og estimeret lønbudget | **VERIFIED** | `test_templates_absence.py`, `batch29.test.mjs`, `batch31.test.mjs`, `batch35.test.mjs` |
| Wave 2 | `US-09` | Samlet læse-overblik i *Fraværskalender* + fraværsgodkendelse m. vagtkonflikt-bekræftelse | **VERIFIED** | `test_templates_absence.py`, `test_batch27_post_verification.py`, `batch29.test.mjs`, `batch31.test.mjs` |
| Wave 3 | `US-17` | Chef-redigerbare vagttjeklister og overleveringsnoter på tværs af åbningsdage | **VERIFIED** | `test_checklists_handover.py` |
| Phase 24 | `FR-033` | Deterministisk *"Auto-udfyld kladde"*-planlægger udelukkende for gulvmedarbejdere | **VERIFIED** | `test_auto_schedule.py`, `batch32.test.mjs`, `batch35.test.mjs` |

---

## 3. Post-Verification & Usability-Test Iterative Phases (`Phases 23–31`, `T141`–`T182`)

| Phase & Tasks | Batch | Scope Summary | Verification Evidence |
| --- | --- | --- | --- |
| **Phase 23 (`T141`–`T145`)** | Batch 27 | Deactivated profile reactivate/delete/email-archive, required `>= 1` competency, employee `UTILGAENGELIGHED` approval flow, `MIN_STAFFING_2` & `SHIFT_TYPE_HOURS`, staff personal settings + Light/Dark theme, unread chat badge & bell sync | `test_batch27_post_verification.py`, `batch27.test.mjs` |
| **Phase 24 (`T146`–`T148`)** | Batch 30 | Deterministic `AutoScheduleService` (`POST /api/v1/schedules/{schedule_id}/auto-fill`) obeying holidays, keyholders, min-2 staff, supervision, absences, 37h weekday priority & ~every-3rd-weekend cadence | `test_auto_schedule.py`, `test_openapi_sync.py` |
| **Phase 25 (`T149`–`T153`)** | Batch 28 | Eliminated chat skeleton/scroll flicker + added `last_message` snippet, WCAG AA dark-mode surface fixes, blocked ineligible open-shift bids + notified eligible staff, tightened `AABNEVAGT <= opens_at` (`09:45` default) | `test_competencies.py`, `test_batch27_post_verification.py`, `batch28.test.mjs` |
| **Phase 26 (`T154`–`T159`)** | Batch 29 | Allowed duplicate-keyholder shift swaps when coverage holds, weekend-aware shift defaults, moved budget panel exclusively to *Lønkontrol*, `chat.read` receipts (*Leveret*/*Læst*), red action badges across nav, locked critical shift alerts ON, auto-bound today shift on clock-in, 9-account store seed (`1×37t` manager + `2×37t`, `2×20t`, `3×15t`, `1×12t` staff) | `test_swaps_sick.py`, `test_time_payroll.py`, `batch29.test.mjs` |
| **Phase 27 (`T160`–`T166`)** | Batch 31 | Read-only *Fraværskalender* with approvals & badge in *Fraværsanmodning*, reordered *Lønkontrol*, immediate auto-release of approved sick shifts + red error toast when `0` colleagues qualify, *"Markér alt som læst"* (`POST /notifications/read-all`), full-month December published schedule seed | `test_swaps_sick.py`, `test_chat_announcements_notifications.py`, `test_batch3_foundation.py`, `batch31.test.mjs` |
| **Phase 28 (`T167`–`T169`)** | Batch 32 | Excluded `BUTIKSCHEF` from payroll control, norm/budget summaries, and default floor-worker scheduling; added non-locking `schedule_preview` CSV example covering all 8 floor employees without relaxing `FR-032` | `test_auto_schedule.py`, `test_time_payroll.py`, `batch32.test.mjs` |
| **Phase 29 (`T170`–`T172`)** | Batch 33 | End-to-end mobile PWA Web Push hardening (`mailto:` VAPID subject, stale `applicationServerKey` renewal, `POST /notifications/test-push`) and same-workday consecutive/split shift support in `REST_11H` (`660` min enforced across distinct workdays) | `test_labour_law.py`, `test_chat_announcements_notifications.py`, `batch33.test.mjs` |
| **Phase 30 (`T173`–`T175`)** | Batch 34 | Visual merging of contiguous same-day employee shifts in *Vagtoversigt* (preserving underlying DB shift rows) and strict per-user Web Push endpoint binding/unbinding (`DELETE /notifications/push-subscriptions`) on logout/account switch | `test_chat_announcements_notifications.py`, `test_rbac_gdpr_revocation.py`, `batch34.test.mjs` |
| **Phase 31 (`T176`–`T182`)** | Batch 35 | Think-aloud usability refinements: renamed nav (*Fraværsanmodning*, *Vagtoversigt*, *Chat*), staff default *"Nyt bytte"* tab, ~1.5s animated auto-fill feedback, compact *Min vagtplan* rows with inline today clock-in/out, staff-first *Vagtoversigt* with `<dialog>` detail modal, date-grouped *Lønkontrol* starting on *Kræver kontrol* + collapsed `<details>` budget panel, IME-safe `Enter` on auth forms, multi-date December `time_entries` seed, and cross-artefact sync | `test_batch3_foundation.py`, `test_batch27_post_verification.py`, `batch35.test.mjs` |

---

## 4. Constitution Principles (`I`–`X`) & Deliverable Verification (`D1`–`D10`)

| Principle / Gate | Verification Evidence | Result |
| --- | --- | --- |
| **I. Spec-Driven Development** | `spec.md`, `plan.md`, `data-model.md`, `tasks.md` (`182 / 182 [X]`), `requirements.md` (`16 / 16 [x]`), `pre-implement.md` (`38 / 38 [x]`), and cross-level updates synchronised through Batch 35 (`T181`). | **PASS** |
| **II. Bilingual Governance** | 100 % Danish UI labels, statuses, compliance warnings, notifications, `.ics` summaries, CSV headers, and all 5 explicit `FR-006` zero-state messages; English source code, identifiers, OpenAPI descriptions, and engineering docs. | **PASS** |
| **III. Strict 3-Layer Backend** | `backend/tests/architecture/test_layer_boundaries.py`: **30 / 30 AST checks passed** (strict downward-only `presentation → business → data`, with `main.py` as sole composition root; zero HTTP/network client imports `pywebpush`/`requests`/`httpx`/`urllib.request` in `business/`; outbound W3C Web Push HTTP delivery isolated in Layer 3 `data/webpush_gateway.py`; synthetic violation guards verified). | **PASS** |
| **IV. OpenAPI 3.0.3 & External Boundaries** | `backend/tests/contract/test_openapi_sync.py`: **4 / 4 passed** with **`DEFERRED_WAVE2_WAVE3_OPERATIONS = frozenset()`** — 100 % of `contracts/openapi.yaml` paths, HTTP methods, response codes, `2xx` media types, parameters, `cookieAuth`, and component schemas match live `app.openapi()`. Swagger UI live on `:8081` (`HTTP 200`). | **PASS** |
| **V. PostgreSQL 17 SSOT & Resilience** | All 31 tables in `001_schema.sql` on named volume `bodyshift_pgdata`; idempotent schema & seed bootstrap (`seed.py`) preserves existing volume rows across container rebuilds/restarts; `pg_dump` / `pg_restore --clean --if-exists` and `HTTP 503 DATABASE_UNAVAILABLE` Danish outage banner with unsaved form-state preservation verified. | **PASS** |
| **VI. Danish Labour-Law & Payroll Authority** | All 9 compliance & store rules (`REST_11H`, `WEEKLY_DAY_OFF`, `MAX_48H_AVG`, `MANDATORY_BREAK_6H`, `SHIFT_CONFLICT`, `KEYHOLDER_COVERAGE`, `NYANSAT_SUPERVISION`, `MIN_STAFFING_2`, `SHIFT_TYPE_HOURS`) + deterministic `FR-033` auto-scheduler + Danish holidays (Store Bededag excluded) + minute-by-minute Copenhagen supplements (`+29`/`+52`/`+58 kr./t`) + immutable `compliance_overrides`, `time_entry_audit_logs`, and `payroll_exports` snapshots verified in `tests/unit/` and `tests/integration/`. | **PASS** |
| **VII. Security, RBAC & GDPR** | `backend/tests/security/test_rbac_gdpr_revocation.py`: complete `401` vs. `403` matrix across manager & employee endpoints, WebSocket CSWSH `Origin` validation + `4401`/`4403` + query-param rejection, instant deactivation lockout across HTTP/WS/`.ics`, per-user Web Push device unbinding on logout, zero phone-number columns, zero colleague wage/sick-note/time-entry leakage, zero secrets in Git. | **PASS** |
| **VIII. Mobile-First PWA & Docker Compose** | 4-service stack (`db`, `backend`, `frontend`, `swagger-ui`) on `bodyshift_internal` publishing only `:8080` and `:8081` with `service_healthy` startup ordering; `manifest.webmanifest`, `sw.js`, PNG icons, Nginx SPA + `/api/` + `/ws` reverse proxy. | **PASS** |
| **IX. Automated Verification** | Full backend `pytest`: **`242 / 242 passed`** (`0` failed); `ruff check src tests`: **`0` errors**; Frontend `tsc --noEmit && vite build`: **Exit 0**; Frontend `npm test`: **`56 / 56 passed`** (`11` suites across `9` test files). | **PASS** |
| **X. Governance, Prompt Log & Ownership** | [README.md](../README.md) (`D2`), [CONTRIBUTE.md](../CONTRIBUTE.md) (`D3`), [docs/prompt-log.md](./prompt-log.md) (`D9`), and this [docs/converge-report.md](./converge-report.md) (`D8`) complete with reviewed AI architecture decisions and single-process WebSocket scalability caveat. | **PASS** |

---

## 5. UI/UX, WCAG 2.1 AA & 19 Design Principles Audit (`T138` & `T144`–`T179`)

All 19 team-authored design principles from `context/team/ui-designprincipper/designprincipper.md` are implemented across `frontend/src/` alongside WCAG 2.1 AA ergonomics:

| # | Design Principle | Concrete Implementation in BodyShift |
| --- | --- | --- |
| 1 | **Enter to submit** | Native `<form>` submission + explicit IME-safe `Enter` (`requestSubmit()`) on `LoginPage.tsx` and `ChangePasswordPage.tsx`, plus `!e.nativeEvent.isComposing` `Enter` to submit / `Shift+Enter` for newline in `VagtOgTeamChatPage.tsx` and `ShiftChecklistHandoverPanel.tsx` (`enterKeyHint`). |
| 2 | **Kerning** | Global optical kerning (`font-kerning: normal; font-feature-settings: "kern" 1, "liga" 1; text-rendering: optimizeLegibility`) and optical heading tracking (`-0.015em`) in `frontend/src/index.css`. |
| 3 | **Tabular numbers** | `font-variant-numeric: tabular-nums` globally on `<time>` and date/time/number inputs in `index.css` plus `.tabular-nums` across `ShiftCard`, `MinVagtplanPage`, `ScheduleBudgetPanel`, `StempelOgTimerPage`, `LoenkontrolOgEksportPage`, `FravaerskalenderPage`, `NotificationBell`, and `ShiftChecklistHandoverPanel`. |
| 4 | **Touch Target** | `min-h-[44px]` / `min-w-[44px]` enforced on all mobile buttons, inline today clock-in/out controls, bottom-nav tabs (`58px`), checkboxes, modal close buttons, and mobile drawer triggers. |
| 5 | **Leading** | Readable unitless body leading (`line-height: 1.55`) and tight heading leading (`1.25`) in `index.css`; `font-size: max(1rem, 1em)` on coarse pointers prevents iOS Safari input auto-zoom. |
| 6 | **Origin-aware animation** | `.origin-popover` (`top right` from notification bell), `.origin-drawer-left` (`left center` mobile drawer), and `.origin-modal` (`center bottom` on mobile, `center` on desktop) in `index.css`. |
| 7 | **OKLCH** | Perceptually uniform The Body Shop emerald scale (`--brand-50`..`--brand-950`) and light/dark surface tokens defined in OKLCH in `index.css` and mapped via `oklch(var(--brand-*) / <alpha-value>)` in `tailwind.config.ts` with `>= 4.5:1` AA text contrast and `@media (forced-colors: active)` fallback. |
| 8 | **Safe area** | `viewport-fit=cover` in `index.html` paired with `.safe-top`, `.safe-bottom`, `.safe-x`, `.pb-safe-nav`, `.safe-modal`, and `.bottom-safe-toast` using `env(safe-area-inset-*)` across `AppShell.tsx`, `MinVagtplanPage.tsx`, and `TeamoversigtPage.tsx`. |
| 9 | **Affordance** | Crisp `.btn-tactile` press feedback, visible `:focus-visible` `2.5px` high-contrast outline (`>= 3:1`), red circular pending-action count badges across navigation items, and non-colour-only icon + Danish text badges across shift types, 3 staffing-gap types, pending `F?` vs `U?` absence cells, and compliance rules. |
| 10 | **Interruptible animation** | Pure CSS property transitions (`transition-property`, `160ms–220ms`) and `prefers-reduced-motion: reduce` instant fallback so users can change course mid-transition with zero lockup. |
| 11 | **Staging the focus** | Danish skip link (*"Spring til hovedindhold"* → `<main id="hovedindhold">`), native `<dialog>` & Tab focus trapping in `AppShell` mobile drawer, `TeamoversigtPage` shift modal, and `ComplianceWarningModal`, plus per-route `document.title` updates. |
| 12 | **Secondary action** | Subtle spring confirmation flourish (`.milestone-toast`), ~1.5s animated calculation state on *"Auto-udfyld kladde"*, and checklist progress bar fill backing up primary user actions. |
| 13 | **Snappy timing** | Interactive UI transition tokens strictly `< 300ms` (`--motion-snappy: 160ms`, `--motion-modal: 220ms`, `--motion-milestone: 260ms`). |
| 14 | **Exaggerated feedback** | Dedicated `.milestone-toast` confirmation motion + non-colour-only *Bekræftet* badge on major milestones (*Vagtplan udgivet*, *Vagtbytte godkendt*, *Stempel ud*, *Løneksport*), contrasted with red `error` toast when `0` colleagues qualify for a released sick shift. |
| 15 | **Overall appeal** | Consistent `rounded-2xl` card language, unified emerald/warm-stone light & dark palette, zero-horizontal-scroll `375px` layout (`overflow-x: clip`), streamlined elongated shift cards on *Min vagtplan*, and all 5 explicit Danish zero-state screens (`FR-006`). |
| 16 | **Bigger hit areas** | `.hit-area-expand` pseudo-element (`inset: -6px`) expanding interactive tap zones on compact toast dismiss/action buttons without altering visual balance. |
| 17 | **Jakob's law** | Familiar 5-tab mobile bottom navigation, WhatsApp-style chat composer (`Enter` sends, `Shift+Enter` newline, *Leveret*/*Læst* checkmarks), top-right notification bell with *"Markér alt som læst"*, and standard calendar grid conventions. |
| 18 | **Frequency of use** | High-frequency everyday actions (inline today clock-in/out on *Min vagtplan*, chat send, checklist item toggle) execute in 1–2 taps without blocking animations; secondary details live in *Vagtoversigt*'s shift modal and collapsed `<details>` panels. |
| 19 | **Gestalt principles** | Consistent proximity, similarity, and closure across compact shift rows, date-grouped *Lønkontrol* entries, grouped sidebar sections (*Daglig drift* / *Butiksledelse* / *Konto*), day/week/month planner columns, and read-only *Fraværskalender* timelines. |

---

## 6. Automated Verification Run Log (`2026-12-13`)

| Check | Command | Observed Result |
| --- | --- | --- |
| Stack Build & Startup | `docker compose up -d --build` | All 4 containers built & started cleanly (`db` healthy → `backend` → `frontend` → `swagger-ui`) |
| Backend Lint | `docker compose exec -T backend ruff check src tests` | `All checks passed!` (`0` errors) |
| Full Backend Suite | `docker compose exec -T backend pytest -q` | **`242 passed`**, `0 failed` (`41.13s`, incl. Layer 3 `webpush_gateway.py` refactor) |
| Architecture AST | `tests/architecture/test_layer_boundaries.py` | **`30 / 30 passed`** (incl. outbound HTTP/network ban in `business/`) |
| OpenAPI 3.0.3 Parity | `tests/contract/test_openapi_sync.py` | **`4 / 4 passed`** (`0` deferred ops) |
| Security / RBAC / GDPR | `tests/security/test_rbac_gdpr_revocation.py` | **All passed** (`401`/`403`/WS/revocation/push-unbind/`503`) |
| Seed & Holiday Matrix | `tests/unit/test_batch3_foundation.py` | **All passed** (isolated PostgreSQL 17 schemas across 7 anchor dates, 9 accounts, full-month schedule & time entries) |
| Frontend Build & Typecheck | `docker build --target builder -t bodyshift-frontend-builder ./frontend` (`tsc --noEmit && vite build`) | **Exit 0** (`0` TS errors) |
| Frontend Unit Tests | `docker run --rm bodyshift-frontend-builder npm test` | **`56 / 56 passed`** (`11` suites across `9` test files, `682.9ms`) |
| Live Stack Health | `http://localhost:8080/api/v1/health`, `:8080/`, `:8081/` | `{"status":"ok","database":"connected"}`, `200`, `200` |
| Volume Persistence & Backup (`D2`/`T139`) | Named volume `bodyshift_pgdata` across `docker compose up -d --build` + `pg_dump -Fc` / `pg_restore --clean --if-exists` + `stop/start db` `503` recovery | Existing `bodyshift_pgdata` rows preserved untouched across rebuilds; backup/restore & `HTTP 503 DATABASE_UNAVAILABLE` → `HTTP 200` recovery verified |

---

## 7. Known Limitations & Post-Exam Roadmap

- **Single-Process WebSocket Hub (`R-10`)**: `ConnectionManager` holds active WebSocket connections in memory inside the single `backend` Uvicorn worker. This fits one independent retail store (`~5–25` staff), whereas horizontal scaling across multiple backend replicas would require PostgreSQL `LISTEN/NOTIFY` or Redis Pub/Sub to fan out real-time broadcasts across workers.
- **External Calendar Refresh Cadence (`SC-004`)**: Apple Calendar and Google Calendar poll RFC 5545 `.ics` subscriptions on provider-controlled intervals; immediate schedule notifications are therefore delivered via in-app WebSockets and W3C Web Push while `.ics` guarantees exact eventual synchronisation including 30-day `STATUS:CANCELLED` tombstones.
