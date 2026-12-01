# Data Model Specification: BodyShift (`PostgreSQL 17`)

**Feature**: `001-bodyshift-mvp`  
**Date**: 2026-11-30  
**Database Engine**: PostgreSQL 17 (`postgres:17-alpine`) — Single Source of Truth (`SSOT`, Principle V)  
**Timezone Convention**: All timestamps stored as `TIMESTAMPTZ` (UTC on disk); all store calendar dates, opening hours, shift rules, and supplement windows evaluated in `Europe/Copenhagen`.

---

## 1. Entity-Relationship Overview

```mermaid
erDiagram
    EMPLOYEES ||--o{ EMPLOYEE_COMPETENCIES : "holds"
    EMPLOYEES ||--o{ SESSIONS : "authenticates"
    EMPLOYEES ||--o{ PUSH_SUBSCRIPTIONS : "registers"
    EMPLOYEES ||--|| NOTIFICATION_PREFERENCES : "configures"
    EMPLOYEES ||--o{ UNAVAILABILITY_RECORDS : "submits"
    EMPLOYEES ||--o{ SHIFTS : "assigned_to"
    EMPLOYEES ||--o{ SHIFT_ASSIGNMENT_TOMBSTONES : "removed_from"
    EMPLOYEES ||--o{ SWAP_REQUESTS : "initiates_or_targets"
    EMPLOYEES ||--o{ SICK_REPORTS : "reports"
    EMPLOYEES ||--o{ TIME_ENTRIES : "clocks"
    EMPLOYEES ||--o{ COMPLIANCE_OVERRIDES : "authorises"

    PLANNING_PERIODS ||--o{ UNAVAILABILITY_RECORDS : "governs"
    PLANNING_PERIODS ||--o| SCHEDULES : "produces"

    SCHEDULES ||--o{ SHIFTS : "contains"
    SHIFT_TYPES ||--o{ SHIFTS : "classifies"
    SHIFT_TYPES ||--o{ CHECKLIST_TEMPLATES : "defines"

    SHIFTS ||--o{ SWAP_REQUESTS : "subject_of"
    SHIFTS ||--o{ SICK_REPORTS : "marked_by"
    SHIFTS ||--o| CHAT_THREADS : "contextual_thread"
    SHIFTS ||--o{ CHECKLIST_COMPLETIONS : "tracks"
    SHIFTS ||--o{ HANDOVER_NOTES : "passes_on"
    SHIFTS ||--o{ TIME_ENTRIES : "planned_for"
    SHIFTS ||--o{ COMPLIANCE_OVERRIDES : "logged_against"
    SHIFTS ||--o{ SHIFT_CHANGE_CONFIRMATIONS : "requires_employee_decision"
    EMPLOYEES ||--o{ SHIFT_CHANGE_CONFIRMATIONS : "accepts_or_declines"

    CHAT_THREADS ||--o{ CHAT_THREAD_MEMBERS : "includes"
    CHAT_THREADS ||--o{ CHAT_MESSAGES : "contains"

    ANNOUNCEMENTS ||--o{ ANNOUNCEMENT_READ_RECEIPTS : "acknowledged_by"
    SHIFT_TEMPLATES ||--o{ SHIFT_TEMPLATE_ITEMS : "contains"
```

---

## 2. Core Relational Tables & Validation Constraints

> **GDPR & Offboarding Invariant (`FR-003`, `FR-005`, `SC-005`)**:
> 1. `employees` intentionally has **no phone number column** anywhere in the schema.
> 2. Historical foreign keys (`shifts.employee_id`, `time_entries.employee_id`, `compliance_overrides.manager_id`, `payroll_exports.exported_by`) use **`ON DELETE RESTRICT`**. Employee offboarding sets `is_active = FALSE`, deletes rows in `sessions` and `push_subscriptions`, and sets `calendar_token = NULL`, preserving 100 % of legal shift and time history.

### 2.1 Access, Profiles, Competencies & Store Configuration (`E1`, `E2`, `E5`)

#### `store_settings` (Single-row configuration, `id = 1`)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `SMALLINT` | `PRIMARY KEY CHECK (id = 1)` | Enforces single-store singleton row |
| `store_name` | `TEXT` | `NOT NULL DEFAULT 'The Body Shop – Frederiksberg Centret'` | Display header & `.ics` location |
| `timezone` | `TEXT` | `NOT NULL DEFAULT 'Europe/Copenhagen'` | Authoritative local rule evaluation zone |
| `supplement_evening_dkk` | `NUMERIC(8,2)` | `NOT NULL DEFAULT 29.00 CHECK (>= 0)` | Mon–Fri 18:00–24:00 (`+29 kr./t`) |
| `supplement_saturday_dkk` | `NUMERIC(8,2)` | `NOT NULL DEFAULT 52.00 CHECK (>= 0)` | Sat 15:00–24:00 (`+52 kr./t`) |
| `supplement_sunday_holiday_dkk` | `NUMERIC(8,2)` | `NOT NULL DEFAULT 58.00 CHECK (>= 0)` | Sun & Danish public holidays (`+58 kr./t`) |
| `weekly_wage_budget_dkk` | `NUMERIC(10,2)` | `NULL CHECK (weekly_wage_budget_dkk >= 0)` | Optional reference budget for `US-08` |
| `vapid_public_key` | `TEXT` | `NULL` | Dev auto-generated VAPID key if env unset (`OQ-4`) |
| `vapid_private_key` | `TEXT` | `NULL` | Dev auto-generated VAPID key if env unset (`OQ-4`) |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Last config update |

#### `store_opening_hours` (7 rows, `weekday` `0` = Monday … `6` = Sunday, `FR-010`)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `weekday` | `SMALLINT` | `PRIMARY KEY CHECK (weekday BETWEEN 0 AND 6)` | ISO weekday (`0=Mon`..`6=Sun`) |
| `is_open` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | Whether store opens on regular weekday |
| `opens_at` | `TIME` | `NOT NULL` | Seeded `10:00` |
| `closes_at` | `TIME` | `NOT NULL CHECK (closes_at > opens_at)` | Seeded `19:00` Mon–Fri, `16:30` Sat–Sun |
| `closed_on_public_holidays` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | Closed by default on Danish public holidays |

#### `employees` (`FR-001`–`FR-005`, `FR-015`)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Immutable employee identifier (`MedarbejderID`) |
| `full_name` | `TEXT` | `NOT NULL CHECK (char_length(trim(full_name)) >= 2)` | Full display name |
| `email` | `TEXT` | `NOT NULL UNIQUE` + `uq_employees_email_lower ON (LOWER(email))` | Case-insensitive normalised login & `salary.dk` email |
| `password_hash` | `TEXT` | `NOT NULL` | `Argon2id` hash (never serialised to DTOs) |
| `role` | `TEXT` | `NOT NULL CHECK (role IN ('BUTIKSCHEF', 'BUTIKSMEDARBEJDER'))` | RBAC role (`403` enforcement) |
| `contract_weekly_hours` | `NUMERIC(4,1)` | `NOT NULL CHECK (contract_weekly_hours > 0 AND contract_weekly_hours <= 48)` | Contracted weekly norm (e.g., `37.0`, `15.0`) |
| `hourly_wage_dkk` | `NUMERIC(8,2)` | `NOT NULL CHECK (hourly_wage_dkk >= 0)` | Base hourly rate (`Timeløn`, hidden from colleagues) |
| `is_active` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | Soft-offboarding flag (`US-01`) |
| `must_change_password` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | Forces password change after temporary password |
| `calendar_token` | `TEXT` | `UNIQUE NULL` | 256-bit URL-safe secret for `.ics` feed; `NULL` on deactivation |
| `deactivated_at` | `TIMESTAMPTZ` | `NULL` | Audit timestamp of deactivation |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Creation timestamp |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Update timestamp |

#### `employee_competencies` (`FR-001`, `FR-011`)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `employee_id` | `UUID` | `NOT NULL REFERENCES employees(id) ON DELETE CASCADE` | Employee reference |
| `competency` | `TEXT` | `NOT NULL CHECK (competency IN ('AABNE_LUKKEANSVARLIG', 'ERFAREN', 'NYANSAT'))` | Store competency tag |
| **PK** | | `PRIMARY KEY (employee_id, competency)` | Prevents duplicate tags |

#### `sessions` (`FR-002`–`FR-004`, Principle VII)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `token_hash` | `TEXT` | `PRIMARY KEY` | SHA-256 digest of opaque 256-bit session cookie token |
| `employee_id` | `UUID` | `NOT NULL REFERENCES employees(id) ON DELETE CASCADE` | Indexed (`idx_sessions_employee_id`) for O(1) revocation |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Login time |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Sliding/fixed session expiry (e.g., `+7 days`) |
| `user_agent` | `TEXT` | `NULL` | Diagnostic metadata |

---

### 2.2 Planning Periods, Unavailability, Schedules, Shifts & Templates (`E2`)

#### `shift_types` (`FR-009`, `OQ-2`)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Shift type ID |
| `code` | `TEXT` | `NOT NULL UNIQUE` | `AABNEVAGT`, `MELLEMVAGT`, `LUKKEVAGT`, `VAREOPFYLDNING` |
| `name_da` | `TEXT` | `NOT NULL` | *Åbnevagt*, *Mellemvagt*, *Lukkevagt*, *Vareopfyldning* |
| `color_hex` | `TEXT` | `NOT NULL` | Visual badge colour in planner & mobile schedule |
| `sort_order` | `SMALLINT` | `NOT NULL DEFAULT 0` | Display order |

#### `planning_periods` (`FR-007`, `FR-008`)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Planning period ID |
| `name` | `TEXT` | `NOT NULL` | e.g., `December 2026` |
| `start_date` | `DATE` | `NOT NULL` | Inclusive period start |
| `end_date` | `DATE` | `NOT NULL CHECK (end_date >= start_date)` | Inclusive period end |
| `wish_deadline_at` | `TIMESTAMPTZ` | `NOT NULL` | Self-service lock deadline (`US-03`) |
| `status` | `TEXT` | `NOT NULL CHECK (status IN ('OPEN_FOR_WISHES', 'LOCKED', 'PUBLISHED'))` | Period lifecycle |
| `created_by` | `UUID` | `NOT NULL REFERENCES employees(id) ON DELETE RESTRICT` | Manager creator |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Created timestamp |

#### `unavailability_records` (`FR-008`, `FR-017` — covers `US-03` & Wave 2 `US-09`)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Record ID |
| `employee_id` | `UUID` | `NOT NULL REFERENCES employees(id) ON DELETE RESTRICT` | Employee |
| `planning_period_id` | `UUID` | `NULL REFERENCES planning_periods(id) ON DELETE SET NULL` | Linked period (optional for future vacation) |
| `record_type` | `TEXT` | `NOT NULL CHECK (record_type IN ('UTILGAENGELIGHED', 'FERIEOENSKE'))` | Unavailability vs. vacation request |
| `starts_at` | `TIMESTAMPTZ` | `NOT NULL` | Start of unavailable interval |
| `ends_at` | `TIMESTAMPTZ` | `NOT NULL CHECK (ends_at > starts_at)` | End of unavailable interval |
| `status` | `TEXT` | `NOT NULL CHECK (status IN ('REGISTRERET', 'AFVENTER', 'GODKENDT', 'AFVIST'))` | `UTILGAENGELIGHED` defaults `REGISTRERET`; `FERIEOENSKE` starts `AFVENTER` |
| `note` | `TEXT` | `NULL` | Employee reason (e.g., *CBS eksamen*) |
| `recorded_by` | `UUID` | `NOT NULL REFERENCES employees(id) ON DELETE RESTRICT` | Self or manager post-deadline (`OQ-2`) |
| `reviewed_by` | `UUID` | `NULL REFERENCES employees(id) ON DELETE RESTRICT` | Manager approver (`US-09`) |
| `reviewed_at` | `TIMESTAMPTZ` | `NULL` | Review timestamp |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Submission time |

#### `schedules` (`FR-009`, `FR-013`)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Schedule container ID |
| `planning_period_id` | `UUID` | `UNIQUE NULL REFERENCES planning_periods(id) ON DELETE SET NULL` | Linked planning period |
| `name` | `TEXT` | `NOT NULL` | e.g., `Vagtplan December 2026` |
| `start_date` | `DATE` | `NOT NULL` | Schedule start date |
| `end_date` | `DATE` | `NOT NULL CHECK (end_date >= start_date)` | Schedule end date |
| `status` | `TEXT` | `NOT NULL CHECK (status IN ('KLADDE', 'UDGIVET'))` | Draft (invisible to employees) vs. Published SSOT |
| `published_at` | `TIMESTAMPTZ` | `NULL` | Initial publication timestamp |
| `published_by` | `UUID` | `NULL REFERENCES employees(id) ON DELETE RESTRICT` | Manager publisher |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Creation timestamp |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Last edit timestamp |

#### `shifts` (`FR-009`–`FR-015`, `FR-018`–`FR-024`)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Stable shift ID (`UID: shift-{id}@bodyshift.local`) |
| `schedule_id` | `UUID` | `NOT NULL REFERENCES schedules(id) ON DELETE CASCADE` | Parent schedule |
| `shift_type_id` | `UUID` | `NOT NULL REFERENCES shift_types(id) ON DELETE RESTRICT` | Shift type & colour |
| `employee_id` | `UUID` | `NULL REFERENCES employees(id) ON DELETE RESTRICT` | Assigned employee (`NULL` = unassigned/uncovered shift) |
| `local_date` | `DATE` | `NOT NULL` | `Europe/Copenhagen` business date of shift start |
| `starts_at` | `TIMESTAMPTZ` | `NOT NULL` | Shift start |
| `ends_at` | `TIMESTAMPTZ` | `NOT NULL CHECK (ends_at > starts_at)` | Shift end |
| `break_minutes` | `SMALLINT` | `NOT NULL DEFAULT 0 CHECK (break_minutes >= 0 AND break_minutes < 240)` | Unpaid contiguous break in minutes (`>=30` required when gross duration `>=6h`) |
| `open_status` | `TEXT` | `NOT NULL DEFAULT 'NONE' CHECK (open_status IN ('NONE', 'LEDIG_VAGT', 'LEDIG_GRUNDET_SYGDOM'))` | Marketplace visibility (`US-10`, `US-13`) |
| `is_sick_reported` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | True when current assignee reported sick (`US-12`) |
| `version` | `INTEGER` | `NOT NULL DEFAULT 1 CHECK (version >= 1)` | Increments on every update; drives `.ics` `SEQUENCE` |
| `notes` | `TEXT` | `NULL` | Optional shift instruction |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Creation time |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Update time |

*Indexes*: `idx_shifts_employee_starts_at (employee_id, starts_at)`, `idx_shifts_schedule_date (schedule_id, local_date)`, `idx_shifts_open_status (open_status) WHERE open_status <> 'NONE'`.

#### `shift_assignment_tombstones` (`FR-015`, `SC-004`)
Records when a published shift is swapped/unassigned away from an employee or deleted so that employee's `.ics` feed emits `STATUS:CANCELLED` with an incremented `SEQUENCE`.
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Tombstone ID |
| `shift_id` | `UUID` | `NOT NULL` | Original shift UUID (not FK-cascaded on shift delete) |
| `employee_id` | `UUID` | `NOT NULL REFERENCES employees(id) ON DELETE CASCADE` | Former assignee whose `.ics` feed needs cancellation |
| `starts_at` | `TIMESTAMPTZ` | `NOT NULL` | Last known start time |
| `ends_at` | `TIMESTAMPTZ` | `NOT NULL` | Last known end time |
| `sequence` | `INTEGER` | `NOT NULL` | `shift.version + 1` at removal |
| `cancelled_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Retained ≥30 days in `.ics` output |

#### `compliance_overrides` (Immutable Audit Log, `FR-012`, Principle VI)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Immutable log ID |
| `context_type` | `TEXT` | `NOT NULL CHECK (context_type IN ('SHIFT_SAVE', 'SCHEDULE_PUBLISH', 'SWAP_APPROVAL'))` | Workflow context |
| `schedule_id` | `UUID` | `NULL REFERENCES schedules(id) ON DELETE SET NULL` | Schedule context |
| `shift_id` | `UUID` | `NULL REFERENCES shifts(id) ON DELETE SET NULL` | Shift context |
| `swap_request_id` | `UUID` | `NULL` | Swap context |
| `rule_code` | `TEXT` | `NOT NULL` | Violated rule code (e.g., `REST_11H`, `KEYHOLDER_COVERAGE`) |
| `warning_message_da` | `TEXT` | `NOT NULL` | Exact Danish warning overridden |
| `justification` | `TEXT` | `NOT NULL CHECK (char_length(trim(justification)) >= 5)` | Mandatory manager explanation |
| `manager_id` | `UUID` | `NOT NULL REFERENCES employees(id) ON DELETE RESTRICT` | Approving *Butikschef* |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Immutable timestamp (no `UPDATE`/`DELETE` repository methods) |

#### `shift_change_confirmations` (Employee Accept/Decline for Overrides & `< 4 Weeks` Notice Edits, `FR-012`, `FR-013`)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Confirmation request ID |
| `shift_id` | `UUID` | `NOT NULL REFERENCES shifts(id) ON DELETE CASCADE` | Affected shift |
| `employee_id` | `UUID` | `NOT NULL REFERENCES employees(id) ON DELETE RESTRICT` | Assigned employee asked to accept or decline |
| `reason_type` | `TEXT` | `NOT NULL CHECK (reason_type IN ('EMERGENCY_OVERRIDE', 'SHORT_NOTICE_EDIT'))` | Trigger cause (`FR-012` override vs. `< 28 days` published-shift time edit) |
| `override_id` | `UUID` | `NULL REFERENCES compliance_overrides(id) ON DELETE SET NULL` | Linked override audit entry (when `EMERGENCY_OVERRIDE`) |
| `previous_starts_at` | `TIMESTAMPTZ` | `NULL` | Prior shift start (used for automatic revert if `SHORT_NOTICE_EDIT` is declined) |
| `previous_ends_at` | `TIMESTAMPTZ` | `NULL` | Prior shift end (used for automatic revert if `SHORT_NOTICE_EDIT` is declined) |
| `new_starts_at` | `TIMESTAMPTZ` | `NOT NULL` | Proposed/applied shift start |
| `new_ends_at` | `TIMESTAMPTZ` | `NOT NULL CHECK (new_ends_at > new_starts_at)` | Proposed/applied shift end |
| `status` | `TEXT` | `NOT NULL DEFAULT 'AFVENTER_MEDARBEJDER' CHECK (status IN ('AFVENTER_MEDARBEJDER', 'ACCEPTERET', 'AFVIST'))` | Employee confirmation state |
| `employee_note` | `TEXT` | `NULL` | Optional employee comment on accept/decline |
| `responded_at` | `TIMESTAMPTZ` | `NULL` | Timestamp of employee decision |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Creation timestamp |

*Index*: `idx_shift_change_confirmations_employee_status (employee_id, status)`.

#### `shift_templates` & `shift_template_items` (Wave 2 `US-08`, `FR-016`)
- `shift_templates`: `id UUID PK`, `name TEXT NOT NULL`, `weeks_count SMALLINT NOT NULL CHECK (weeks_count IN (1, 2, 4))`, `created_by UUID REFERENCES employees(id)`, `created_at TIMESTAMPTZ`.
- `shift_template_items`: `id UUID PK`, `template_id UUID REFERENCES shift_templates(id) ON DELETE CASCADE`, `week_offset SMALLINT CHECK (week_offset BETWEEN 0 AND 3)`, `weekday SMALLINT CHECK (weekday BETWEEN 0 AND 6)`, `shift_type_id UUID REFERENCES shift_types(id)`, `employee_id UUID NULL REFERENCES employees(id)`, `start_time TIME NOT NULL`, `end_time TIME NOT NULL`, `break_minutes SMALLINT NOT NULL DEFAULT 0`.

---

### 2.3 Shift Swaps, Open-Shift Claims & Acute Sickness (`E3`)

#### `swap_requests` (`FR-018`–`FR-021`, `FR-024`)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Swap/claim request ID |
| `request_type` | `TEXT` | `NOT NULL CHECK (request_type IN ('DIRECT_SWAP_1_TO_1', 'DIRECT_HANDOVER', 'OPEN_SHIFT_CLAIM', 'SICK_SHIFT_CLAIM'))` | Variant of swap/claim |
| `source_shift_id` | `UUID` | `NOT NULL REFERENCES shifts(id) ON DELETE CASCADE` | Shift being handed over / claimed |
| `counter_shift_id` | `UUID` | `NULL REFERENCES shifts(id) ON DELETE CASCADE` | Offered colleague shift (required only for `DIRECT_SWAP_1_TO_1`) |
| `requester_id` | `UUID` | `NOT NULL REFERENCES employees(id) ON DELETE RESTRICT` | Initiating employee (or claiming colleague on open/sick shifts) |
| `target_employee_id` | `UUID` | `NOT NULL REFERENCES employees(id) ON DELETE RESTRICT` | Colleague taking `source_shift_id` |
| `status` | `TEXT` | `NOT NULL CHECK (status IN ('AFVENTER_KOLLEGA', 'AFVENTER_CHEF', 'GODKENDT', 'AFVIST_KOLLEGA', 'AFVIST_CHEF', 'UDLOEBET', 'ANNULLERET'))` | Live status state machine |
| `initiated_from_chat_message_id` | `UUID` | `NULL` | Traceability when triggered via `"Overtag"` in shift chat (`US-14`) |
| `note` | `TEXT` | `NULL` | Optional colleague/manager note |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | `LEAST(created_at + 24h, shift.starts_at - 2h)` while `AFVENTER_KOLLEGA`; updated to `shift.starts_at` once `AFVENTER_CHEF` (`OQ-2`, `FR-020`) |
| `colleague_responded_at` | `TIMESTAMPTZ` | `NULL` | Colleague accept/decline timestamp |
| `reviewed_by` | `UUID` | `NULL REFERENCES employees(id) ON DELETE RESTRICT` | Approving/rejecting *Butikschef* |
| `reviewed_at` | `TIMESTAMPTZ` | `NULL` | Manager decision timestamp |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Creation timestamp |

#### `sick_reports` (`FR-022`, `FR-023`)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Sick report ID |
| `shift_id` | `UUID` | `NOT NULL REFERENCES shifts(id) ON DELETE RESTRICT` | Affected scheduled shift |
| `employee_id` | `UUID` | `NOT NULL REFERENCES employees(id) ON DELETE RESTRICT` | Sick employee |
| `note` | `TEXT` | `NULL` | Short note visible ONLY to employee & *Butikschef* (GDPR health privacy) |
| `status` | `TEXT` | `NOT NULL DEFAULT 'AFVENTER_CHEF' CHECK (status IN ('AFVENTER_CHEF', 'GODKENDT', 'AFVIST'))` | Manager approval required before shift becomes active/sick-reported (`FR-022`) |
| `reviewed_by` | `UUID` | `NULL REFERENCES employees(id) ON DELETE RESTRICT` | *Butikschef* who approved/rejected |
| `reviewed_at` | `TIMESTAMPTZ` | `NULL` | Review timestamp (15-min manager reversal grace window) |
| `released_as_open_at` | `TIMESTAMPTZ` | `NULL` | Timestamp when manager clicked *Frigiv akut vagt* (`US-13`) |
| `released_by` | `UUID` | `NULL REFERENCES employees(id) ON DELETE RESTRICT` | Manager who released shift |
| `reported_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Report timestamp |

---

### 2.4 Contextual Shift Chat, Messaging, Announcements, Notifications & Checklists (`E4`)

#### `chat_threads` & `chat_thread_members` & `chat_messages` (`FR-024`, `FR-026`)
- `chat_threads`:
  - `id UUID PRIMARY KEY DEFAULT gen_random_uuid()`
  - `thread_type TEXT NOT NULL CHECK (thread_type IN ('SHIFT', 'STORE_GROUP', 'DIRECT_1_TO_1'))`
  - `shift_id UUID UNIQUE NULL REFERENCES shifts(id) ON DELETE CASCADE` (set iff `thread_type = 'SHIFT'`)
  - `direct_pair_key TEXT UNIQUE NULL` (canonical `"<min_uuid>:<max_uuid>"` iff `thread_type = 'DIRECT_1_TO_1'`)
  - `title TEXT NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `chat_thread_members` (used for `DIRECT_1_TO_1` membership & unread tracking):
  - `thread_id UUID REFERENCES chat_threads(id) ON DELETE CASCADE`, `employee_id UUID REFERENCES employees(id) ON DELETE CASCADE`, `last_read_at TIMESTAMPTZ NULL`, `PRIMARY KEY (thread_id, employee_id)`
- `chat_messages`:
  - `id UUID PRIMARY KEY DEFAULT gen_random_uuid()`
  - `thread_id UUID NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE`
  - `sender_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT`
  - `body TEXT NOT NULL CHECK (char_length(trim(body)) BETWEEN 1 AND 2000)`
  - `message_kind TEXT NOT NULL DEFAULT 'TEXT' CHECK (message_kind IN ('TEXT', 'SHIFT_TAKEOVER_REQUEST', 'SYSTEM_EVENT'))`
  - `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()` (Indexed `idx_chat_messages_thread_created (thread_id, created_at)`)

#### `announcements` & `announcement_read_receipts` (`FR-025`, `US-15`)
- `announcements`:
  - `id UUID PRIMARY KEY DEFAULT gen_random_uuid()`
  - `title TEXT NOT NULL`, `body TEXT NOT NULL`
  - `target_audience TEXT NOT NULL CHECK (target_audience IN ('ALL', 'AABNE_LUKKEANSVARLIG', 'ERFAREN', 'NYANSAT'))`
  - `author_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT`
  - `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `announcement_read_receipts`:
  - `announcement_id UUID NOT NULL REFERENCES announcements(id) ON DELETE CASCADE`
  - `employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT`
  - `read_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - `PRIMARY KEY (announcement_id, employee_id)`

#### `notifications`, `notification_preferences` & `push_subscriptions` (`FR-027`, `US-16`)
- `notifications`:
  - `id UUID PRIMARY KEY DEFAULT gen_random_uuid()`
  - `recipient_id UUID NOT NULL REFERENCES employees(id) ON DELETE CASCADE`
  - `category TEXT NOT NULL CHECK (category IN ('CRITICAL_SHIFT', 'SWAP_AND_SICK', 'ANNOUNCEMENT', 'GROUP_CHAT', 'DIRECT_CHAT', 'TIME_AND_PAYROLL'))`
  - `title_da TEXT NOT NULL`, `body_da TEXT NOT NULL`, `link_path TEXT NULL`
  - `is_read BOOLEAN NOT NULL DEFAULT FALSE`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `notification_preferences`:
  - `employee_id UUID PRIMARY KEY REFERENCES employees(id) ON DELETE CASCADE`
  - `mute_group_chat BOOLEAN NOT NULL DEFAULT FALSE`
  - `quiet_on_days_off BOOLEAN NOT NULL DEFAULT TRUE`
  - `receive_critical_shift_alerts BOOLEAN NOT NULL DEFAULT TRUE`
  - `web_push_enabled BOOLEAN NOT NULL DEFAULT TRUE`
  - `updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `push_subscriptions`:
  - `id UUID PRIMARY KEY DEFAULT gen_random_uuid()`
  - `employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE CASCADE`
  - `endpoint TEXT NOT NULL UNIQUE`, `p256dh_key TEXT NOT NULL`, `auth_key TEXT NOT NULL`
  - `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`

#### `checklist_templates`, `checklist_completions` & `handover_notes` (Wave 3 `US-17`, `FR-028`)
- `checklist_templates`: `id UUID PK`, `shift_type_id UUID REFERENCES shift_types(id) ON DELETE CASCADE`, `item_text_da TEXT NOT NULL`, `sort_order SMALLINT NOT NULL DEFAULT 0`.
- `checklist_completions`: `shift_id UUID REFERENCES shifts(id) ON DELETE CASCADE`, `checklist_item_id UUID REFERENCES checklist_templates(id) ON DELETE CASCADE`, `completed_by UUID REFERENCES employees(id) ON DELETE RESTRICT`, `completed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`, `PRIMARY KEY (shift_id, checklist_item_id)`.
- `handover_notes`: `id UUID PK`, `shift_id UUID NOT NULL REFERENCES shifts(id) ON DELETE CASCADE`, `local_date DATE NOT NULL`, `author_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT`, `note_body TEXT NOT NULL CHECK (char_length(trim(note_body)) BETWEEN 1 AND 1000)`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`.

---

### 2.5 Digital Time Tracking, Deviations & Payroll Exports (`E5`)

#### `time_entries` (`FR-029`–`FR-031`, `US-18`, `US-19`)
| Column | Type | Constraints | Purpose |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY DEFAULT gen_random_uuid()` | Statutory time record ID |
| `employee_id` | `UUID` | `NOT NULL REFERENCES employees(id) ON DELETE RESTRICT` | Employee |
| `shift_id` | `UUID` | `NULL REFERENCES shifts(id) ON DELETE RESTRICT` | Planned shift (`NULL` for unscheduled emergency call-in) |
| `pay_period` | `TEXT` | `NOT NULL CHECK (pay_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$')` | `YYYY-MM` in `Europe/Copenhagen` |
| `clock_in_at` | `TIMESTAMPTZ` | `NOT NULL` | Actual or corrected start |
| `clock_out_at` | `TIMESTAMPTZ` | `NULL CHECK (clock_out_at IS NULL OR clock_out_at > clock_in_at)` | `NULL` while actively clocked in |
| `break_minutes` | `SMALLINT` | `NOT NULL DEFAULT 0 CHECK (break_minutes >= 0)` | Unpaid contiguous break minutes (copied from linked `shift.break_minutes` on clock-in; `30` default for unscheduled shifts `>=6h`) |
| `requested_clock_in_at` | `TIMESTAMPTZ` | `NULL` | Employee-submitted deviation start (`FR-030`) |
| `requested_clock_out_at` | `TIMESTAMPTZ` | `NULL` | Employee-submitted deviation end (`FR-030`) |
| `deviation_comment` | `TEXT` | `NULL` | Employee explanation (e.g., *30 min ekstra pga. travlhed*) |
| `manager_note` | `TEXT` | `NULL` | Manager review/adjustment note |
| `status` | `TEXT` | `NOT NULL CHECK (status IN ('REGISTRERET', 'AFVENTER_GODKENDELSE', 'GODKENDT', 'AFVIST_RETUR'))` | Approval lifecycle (`TM3` Fase 3) |
| `approved_by` | `UUID` | `NULL REFERENCES employees(id) ON DELETE RESTRICT` | `NULL` when system-auto-approved within ±5m; manager UUID otherwise |
| `approval_source` | `TEXT` | `NULL CHECK (approval_source IN ('AUTO_WITHIN_5M', 'MANAGER_APPROVED'))` | Distinguishes automatic ±5m match vs. manager sign-off |
| `approved_at` | `TIMESTAMPTZ` | `NULL` | Approval lock timestamp |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Initial clock-in timestamp |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Last update |

*Critical Partial Unique Index (`FR-029`)*:
```sql
CREATE UNIQUE INDEX uq_time_entries_single_open_clockin
    ON time_entries (employee_id)
    WHERE clock_out_at IS NULL;
```
Guarantees at the PostgreSQL transaction level that no employee can ever hold two simultaneous open clock-ins, even under concurrent mobile requests.

#### `time_entry_audit_logs` & `payroll_exports` (Immutable Audit Logs, `FR-031`, `FR-032`, `SC-008`)
- `time_entry_audit_logs`: `id UUID PK`, `time_entry_id UUID NOT NULL REFERENCES time_entries(id) ON DELETE RESTRICT`, `actor_id UUID NULL REFERENCES employees(id) ON DELETE RESTRICT`, `action TEXT NOT NULL CHECK (action IN ('CLOCK_IN', 'CLOCK_OUT_AUTO_APPROVED', 'CLOCK_OUT_DEVIATION', 'DEVIATION_SUBMITTED', 'MANAGER_APPROVED', 'MANAGER_ADJUSTED_APPROVED', 'MANAGER_REJECTED_RETURN'))`, `previous_snapshot JSONB NULL`, `new_snapshot JSONB NOT NULL`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`.
- `payroll_exports`: `id UUID PK`, `pay_period TEXT NOT NULL UNIQUE`, `exported_by UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT`, `employee_count INTEGER NOT NULL`, `total_gross_dkk NUMERIC(12,2) NOT NULL`, `csv_content TEXT NOT NULL`, `csv_sha256 TEXT NOT NULL`, `exported_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`. (Persists the exact frozen UTF-8 CSV snapshot on first export so re-downloads always return identical historical totals even if `hourly_wage_dkk` or supplement rates change later.)

---

## 3. Domain State Transitions

### 3.1 Shift Swap & Open-Shift Request State Machine (`FR-018`–`FR-021`)

```mermaid
stateDiagram-v2
    [*] --> AFVENTER_KOLLEGA : Direct 1-to-1 / Handover created
    [*] --> AFVENTER_CHEF : Eligible colleague claims Open/Sick shift (or clicks "Overtag" in chat)
    AFVENTER_KOLLEGA --> AFVENTER_CHEF : Target colleague accepts
    AFVENTER_KOLLEGA --> AFVIST_KOLLEGA : Target colleague declines
    AFVENTER_KOLLEGA --> UDLOEBET : 24h elapsed or <2h before shift start
    AFVENTER_KOLLEGA --> ANNULLERET : Requester cancels / employee deactivated
    AFVENTER_CHEF --> GODKENDT : Butikschef approves (validates rules or logs override; cancels competing requests)
    AFVENTER_CHEF --> AFVIST_CHEF : Butikschef rejects
    AFVENTER_CHEF --> UDLOEBET : Shift start reached without approval
    AFVENTER_CHEF --> ANNULLERET : Competing request approved / employee deactivated
```

### 3.2 Time Entry Lifecycle (`FR-029`–`FR-032`, `TM3` Fase 3)

```mermaid
stateDiagram-v2
    [*] --> REGISTRERET : Employee clocks in (clock_out_at IS NULL)
    REGISTRERET --> GODKENDT : Clock out within ±5m of planned shift (AUTO_WITHIN_5M)
    REGISTRERET --> AFVENTER_GODKENDELSE : Clock out >±5m from plan, unscheduled shift, or employee submits deviation
    GODKENDT --> AFVENTER_GODKENDELSE : Employee submits post-shift correction (AUTO_WITHIN_5M only & no payroll_exports row for period)
    AFVENTER_GODKENDELSE --> GODKENDT : Butikschef approves / adjusts & approves (locked with audit log)
    AFVENTER_GODKENDELSE --> AFVIST_RETUR : Butikschef returns for employee revision ("Nej (retur)")
    AFVIST_RETUR --> AFVENTER_GODKENDELSE : Employee updates deviation & resubmits
```

---

## 4. Automatic Seed Data Profile (`docker compose up`)

On first startup against an empty `bodyshift_pgdata` volume, `data/seed.py` populates a realistic **The Body Shop – Frederiksberg Centret** dataset matching the team's empirical case (`TM1`–`TM3`):
1. **Store settings & opening hours**: Mon–Fri `10:00–19:00`, Sat–Sun `10:00–16:30`, public holidays closed; supplements `+29` / `+52` / `+58 kr./t`.
2. **Shift types & checklists**: *Åbnevagt* (`#1B5E20`), *Mellemvagt* (`#0277BD`), *Lukkevagt* (`#6A1B9A`), *Vareopfyldning* (`#EF6C00`), with Danish opening/closing checklist items (`US-17`).
3. **Seeded accounts** (all with `must_change_password = FALSE` for seeded demo accounts, plus ability to create new `must_change_password = TRUE` accounts via `US-01`):
   - **Anna Jacobsen** (`anna@bodyshift.dk`, `BUTIKSCHEF`, `37.0t`, *Åbne-/lukkeansvarlig* + *Erfaren*)
   - **Jasmina El-Khoury** (`jasmina@bodyshift.dk`, `BUTIKSMEDARBEJDER`, `20.0t`, *Åbne-/lukkeansvarlig* + *Erfaren*)
   - **Freja Lindholm** (`freja@bodyshift.dk`, `BUTIKSMEDARBEJDER`, `15.0t`, *Erfaren* — Persona 1)
   - **Maja Sørensen** (`maja@bodyshift.dk`, `BUTIKSMEDARBEJDER`, `37.0t`, *Åbne-/lukkeansvarlig* + *Erfaren*)
   - **Sofie Nørgaard** (`sofie@bodyshift.dk`, `BUTIKSMEDARBEJDER`, `12.0t`, *Nyansat* — tests solo-*Nyansat* & keyholder constraints)
4. **Operational data**: One *Udgivet* current-month schedule, one *Kladde* next-month schedule with an open planning period and sample CBS exam unavailability from Freja, one pending shift swap & contextual shift chat thread, one store announcement with partial read receipts, and approved + pending-deviation time entries ready to test `salary.dk` export validation.
