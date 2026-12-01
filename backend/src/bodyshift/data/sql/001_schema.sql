-- BodyShift PostgreSQL 17 Idempotent Schema DDL
-- Single Source of Truth (SSOT) covering all 31 relational tables & indexes
-- Reference: specs/001-bodyshift-mvp/data-model.md
-- Timezone convention: all timestamps stored as TIMESTAMPTZ (UTC on disk);
-- store dates, opening hours, compliance rules, and supplements evaluated in Europe/Copenhagen.

-- =============================================================================
-- 1. Access, Profiles, Competencies & Store Configuration (E1, E2, E5)
-- =============================================================================

-- 1/31: store_settings (singleton row id = 1)
CREATE TABLE IF NOT EXISTS store_settings (
    id SMALLINT PRIMARY KEY CHECK (id = 1),
    store_name TEXT NOT NULL DEFAULT 'The Body Shop – Frederiksberg Centret',
    timezone TEXT NOT NULL DEFAULT 'Europe/Copenhagen',
    supplement_evening_dkk NUMERIC(8,2) NOT NULL DEFAULT 29.00 CHECK (supplement_evening_dkk >= 0),
    supplement_saturday_dkk NUMERIC(8,2) NOT NULL DEFAULT 52.00 CHECK (supplement_saturday_dkk >= 0),
    supplement_sunday_holiday_dkk NUMERIC(8,2) NOT NULL DEFAULT 58.00 CHECK (supplement_sunday_holiday_dkk >= 0),
    weekly_wage_budget_dkk NUMERIC(10,2) NULL CHECK (weekly_wage_budget_dkk >= 0),
    vapid_public_key TEXT NULL,
    vapid_private_key TEXT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2/31: store_opening_hours (7 weekday rows: 0 = Monday .. 6 = Sunday)
CREATE TABLE IF NOT EXISTS store_opening_hours (
    weekday SMALLINT PRIMARY KEY CHECK (weekday BETWEEN 0 AND 6),
    is_open BOOLEAN NOT NULL DEFAULT TRUE,
    opens_at TIME NOT NULL,
    closes_at TIME NOT NULL CHECK (closes_at > opens_at),
    closed_on_public_holidays BOOLEAN NOT NULL DEFAULT TRUE
);

-- 3/31: employees (GDPR: intentionally NO phone number column)
CREATE TABLE IF NOT EXISTS employees (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    full_name TEXT NOT NULL CHECK (char_length(trim(full_name)) >= 2),
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('BUTIKSCHEF', 'BUTIKSMEDARBEJDER')),
    contract_weekly_hours NUMERIC(4,1) NOT NULL CHECK (contract_weekly_hours > 0 AND contract_weekly_hours <= 48),
    hourly_wage_dkk NUMERIC(8,2) NOT NULL CHECK (hourly_wage_dkk >= 0),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    must_change_password BOOLEAN NOT NULL DEFAULT TRUE,
    calendar_token TEXT UNIQUE NULL,
    deactivated_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_employees_email_lower
    ON employees (LOWER(email));

-- 4/31: employee_competencies
CREATE TABLE IF NOT EXISTS employee_competencies (
    employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    competency TEXT NOT NULL CHECK (competency IN ('AABNE_LUKKEANSVARLIG', 'ERFAREN', 'NYANSAT')),
    PRIMARY KEY (employee_id, competency)
);

-- 5/31: sessions (server-side HttpOnly session store for O(1) revocation)
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    user_agent TEXT NULL
);

CREATE INDEX IF NOT EXISTS idx_sessions_employee_id
    ON sessions (employee_id);

-- =============================================================================
-- 2. Planning Periods, Unavailability, Schedules, Shifts & Templates (E2)
-- =============================================================================

-- 6/31: shift_types
CREATE TABLE IF NOT EXISTS shift_types (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code TEXT NOT NULL UNIQUE,
    name_da TEXT NOT NULL,
    color_hex TEXT NOT NULL,
    sort_order SMALLINT NOT NULL DEFAULT 0
);

-- 7/31: planning_periods
CREATE TABLE IF NOT EXISTS planning_periods (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL CHECK (end_date >= start_date),
    wish_deadline_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('OPEN_FOR_WISHES', 'LOCKED', 'PUBLISHED')),
    created_by UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 8/31: unavailability_records
CREATE TABLE IF NOT EXISTS unavailability_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    planning_period_id UUID NULL REFERENCES planning_periods(id) ON DELETE SET NULL,
    record_type TEXT NOT NULL CHECK (record_type IN ('UTILGAENGELIGHED', 'FERIEOENSKE')),
    starts_at TIMESTAMPTZ NOT NULL,
    ends_at TIMESTAMPTZ NOT NULL CHECK (ends_at > starts_at),
    status TEXT NOT NULL CHECK (status IN ('REGISTRERET', 'AFVENTER', 'GODKENDT', 'AFVIST')),
    note TEXT NULL,
    recorded_by UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    reviewed_by UUID NULL REFERENCES employees(id) ON DELETE RESTRICT,
    reviewed_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 9/31: schedules
CREATE TABLE IF NOT EXISTS schedules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    planning_period_id UUID UNIQUE NULL REFERENCES planning_periods(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL CHECK (end_date >= start_date),
    status TEXT NOT NULL CHECK (status IN ('KLADDE', 'UDGIVET')),
    published_at TIMESTAMPTZ NULL,
    published_by UUID NULL REFERENCES employees(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 10/31: shifts
CREATE TABLE IF NOT EXISTS shifts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    schedule_id UUID NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    shift_type_id UUID NOT NULL REFERENCES shift_types(id) ON DELETE RESTRICT,
    employee_id UUID NULL REFERENCES employees(id) ON DELETE RESTRICT,
    local_date DATE NOT NULL,
    starts_at TIMESTAMPTZ NOT NULL,
    ends_at TIMESTAMPTZ NOT NULL CHECK (ends_at > starts_at),
    break_minutes SMALLINT NOT NULL DEFAULT 0 CHECK (break_minutes >= 0 AND break_minutes < 240),
    open_status TEXT NOT NULL DEFAULT 'NONE' CHECK (open_status IN ('NONE', 'LEDIG_VAGT', 'LEDIG_GRUNDET_SYGDOM')),
    is_sick_reported BOOLEAN NOT NULL DEFAULT FALSE,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    notes TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_shifts_employee_starts_at
    ON shifts (employee_id, starts_at);

CREATE INDEX IF NOT EXISTS idx_shifts_schedule_date
    ON shifts (schedule_id, local_date);

CREATE INDEX IF NOT EXISTS idx_shifts_open_status
    ON shifts (open_status)
    WHERE open_status <> 'NONE';

-- 11/31: shift_assignment_tombstones (for RFC 5545 .ics STATUS:CANCELLED)
CREATE TABLE IF NOT EXISTS shift_assignment_tombstones (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    shift_id UUID NOT NULL,
    employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    starts_at TIMESTAMPTZ NOT NULL,
    ends_at TIMESTAMPTZ NOT NULL,
    sequence INTEGER NOT NULL,
    cancelled_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 12/31: compliance_overrides (immutable audit log)
CREATE TABLE IF NOT EXISTS compliance_overrides (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    context_type TEXT NOT NULL CHECK (context_type IN ('SHIFT_SAVE', 'SCHEDULE_PUBLISH', 'SWAP_APPROVAL')),
    schedule_id UUID NULL REFERENCES schedules(id) ON DELETE SET NULL,
    shift_id UUID NULL REFERENCES shifts(id) ON DELETE SET NULL,
    swap_request_id UUID NULL,
    rule_code TEXT NOT NULL,
    warning_message_da TEXT NOT NULL,
    justification TEXT NOT NULL CHECK (char_length(trim(justification)) >= 5),
    manager_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 13/31: shift_change_confirmations
CREATE TABLE IF NOT EXISTS shift_change_confirmations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    shift_id UUID NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
    employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    reason_type TEXT NOT NULL CHECK (reason_type IN ('EMERGENCY_OVERRIDE', 'SHORT_NOTICE_EDIT')),
    override_id UUID NULL REFERENCES compliance_overrides(id) ON DELETE SET NULL,
    previous_starts_at TIMESTAMPTZ NULL,
    previous_ends_at TIMESTAMPTZ NULL,
    new_starts_at TIMESTAMPTZ NOT NULL,
    new_ends_at TIMESTAMPTZ NOT NULL CHECK (new_ends_at > new_starts_at),
    status TEXT NOT NULL DEFAULT 'AFVENTER_MEDARBEJDER' CHECK (status IN ('AFVENTER_MEDARBEJDER', 'ACCEPTERET', 'AFVIST')),
    employee_note TEXT NULL,
    responded_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_shift_change_confirmations_employee_status
    ON shift_change_confirmations (employee_id, status);

-- 14/31: shift_templates (Wave 2 US-08)
CREATE TABLE IF NOT EXISTS shift_templates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    weeks_count SMALLINT NOT NULL CHECK (weeks_count IN (1, 2, 4)),
    created_by UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 15/31: shift_template_items (Wave 2 US-08)
CREATE TABLE IF NOT EXISTS shift_template_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    template_id UUID NOT NULL REFERENCES shift_templates(id) ON DELETE CASCADE,
    week_offset SMALLINT NOT NULL CHECK (week_offset BETWEEN 0 AND 3),
    weekday SMALLINT NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    shift_type_id UUID NOT NULL REFERENCES shift_types(id) ON DELETE RESTRICT,
    employee_id UUID NULL REFERENCES employees(id) ON DELETE SET NULL,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    break_minutes SMALLINT NOT NULL DEFAULT 0 CHECK (break_minutes >= 0 AND break_minutes < 240)
);

-- =============================================================================
-- 3. Shift Swaps, Open-Shift Claims & Acute Sickness (E3)
-- =============================================================================

-- 16/31: swap_requests
CREATE TABLE IF NOT EXISTS swap_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_type TEXT NOT NULL CHECK (request_type IN ('DIRECT_SWAP_1_TO_1', 'DIRECT_HANDOVER', 'OPEN_SHIFT_CLAIM', 'SICK_SHIFT_CLAIM')),
    source_shift_id UUID NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
    counter_shift_id UUID NULL REFERENCES shifts(id) ON DELETE CASCADE,
    requester_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    target_employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    status TEXT NOT NULL CHECK (status IN ('AFVENTER_KOLLEGA', 'AFVENTER_CHEF', 'GODKENDT', 'AFVIST_KOLLEGA', 'AFVIST_CHEF', 'UDLOEBET', 'ANNULLERET')),
    initiated_from_chat_message_id UUID NULL,
    note TEXT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    colleague_responded_at TIMESTAMPTZ NULL,
    reviewed_by UUID NULL REFERENCES employees(id) ON DELETE RESTRICT,
    reviewed_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 17/31: sick_reports
CREATE TABLE IF NOT EXISTS sick_reports (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    shift_id UUID NOT NULL REFERENCES shifts(id) ON DELETE RESTRICT,
    employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    note TEXT NULL,
    status TEXT NOT NULL DEFAULT 'AFVENTER_CHEF' CHECK (status IN ('AFVENTER_CHEF', 'GODKENDT', 'AFVIST')),
    reviewed_by UUID NULL REFERENCES employees(id) ON DELETE RESTRICT,
    reviewed_at TIMESTAMPTZ NULL,
    released_as_open_at TIMESTAMPTZ NULL,
    released_by UUID NULL REFERENCES employees(id) ON DELETE RESTRICT,
    reported_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- =============================================================================
-- 4. Contextual Shift Chat, Messaging, Announcements, Notifications & Checklists (E4)
-- =============================================================================

-- 18/31: chat_threads
CREATE TABLE IF NOT EXISTS chat_threads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_type TEXT NOT NULL CHECK (thread_type IN ('SHIFT', 'STORE_GROUP', 'DIRECT_1_TO_1')),
    shift_id UUID UNIQUE NULL REFERENCES shifts(id) ON DELETE CASCADE,
    direct_pair_key TEXT UNIQUE NULL,
    title TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 19/31: chat_thread_members
CREATE TABLE IF NOT EXISTS chat_thread_members (
    thread_id UUID NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
    employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    last_read_at TIMESTAMPTZ NULL,
    PRIMARY KEY (thread_id, employee_id)
);

-- 20/31: chat_messages
CREATE TABLE IF NOT EXISTS chat_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id UUID NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
    sender_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    body TEXT NOT NULL CHECK (char_length(trim(body)) BETWEEN 1 AND 2000),
    message_kind TEXT NOT NULL DEFAULT 'TEXT' CHECK (message_kind IN ('TEXT', 'SHIFT_TAKEOVER_REQUEST', 'SYSTEM_EVENT')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_thread_created
    ON chat_messages (thread_id, created_at);

-- 21/31: announcements
CREATE TABLE IF NOT EXISTS announcements (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    target_audience TEXT NOT NULL CHECK (target_audience IN ('ALL', 'AABNE_LUKKEANSVARLIG', 'ERFAREN', 'NYANSAT')),
    author_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 22/31: announcement_read_receipts
CREATE TABLE IF NOT EXISTS announcement_read_receipts (
    announcement_id UUID NOT NULL REFERENCES announcements(id) ON DELETE CASCADE,
    employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    read_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (announcement_id, employee_id)
);

-- 23/31: notifications
CREATE TABLE IF NOT EXISTS notifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    recipient_id UUID NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    category TEXT NOT NULL CHECK (category IN ('CRITICAL_SHIFT', 'SWAP_AND_SICK', 'ANNOUNCEMENT', 'GROUP_CHAT', 'DIRECT_CHAT', 'TIME_AND_PAYROLL')),
    title_da TEXT NOT NULL,
    body_da TEXT NOT NULL,
    link_path TEXT NULL,
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_notifications_recipient_created
    ON notifications (recipient_id, created_at DESC);

-- 24/31: notification_preferences
CREATE TABLE IF NOT EXISTS notification_preferences (
    employee_id UUID PRIMARY KEY REFERENCES employees(id) ON DELETE CASCADE,
    mute_group_chat BOOLEAN NOT NULL DEFAULT FALSE,
    quiet_on_days_off BOOLEAN NOT NULL DEFAULT TRUE,
    receive_critical_shift_alerts BOOLEAN NOT NULL DEFAULT TRUE,
    web_push_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 25/31: push_subscriptions
CREATE TABLE IF NOT EXISTS push_subscriptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE CASCADE,
    endpoint TEXT NOT NULL UNIQUE,
    p256dh_key TEXT NOT NULL,
    auth_key TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 26/31: checklist_templates (Wave 3 US-17)
CREATE TABLE IF NOT EXISTS checklist_templates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    shift_type_id UUID NOT NULL REFERENCES shift_types(id) ON DELETE CASCADE,
    item_text_da TEXT NOT NULL,
    sort_order SMALLINT NOT NULL DEFAULT 0
);

-- 27/31: checklist_completions (Wave 3 US-17)
CREATE TABLE IF NOT EXISTS checklist_completions (
    shift_id UUID NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
    checklist_item_id UUID NOT NULL REFERENCES checklist_templates(id) ON DELETE CASCADE,
    completed_by UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    completed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (shift_id, checklist_item_id)
);

-- 28/31: handover_notes (Wave 3 US-17)
CREATE TABLE IF NOT EXISTS handover_notes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    shift_id UUID NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
    local_date DATE NOT NULL,
    author_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    note_body TEXT NOT NULL CHECK (char_length(trim(note_body)) BETWEEN 1 AND 1000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- =============================================================================
-- 5. Digital Time Tracking, Deviations & Payroll Exports (E5)
-- =============================================================================

-- 29/31: time_entries
CREATE TABLE IF NOT EXISTS time_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    employee_id UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    shift_id UUID NULL REFERENCES shifts(id) ON DELETE RESTRICT,
    pay_period TEXT NOT NULL CHECK (pay_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    clock_in_at TIMESTAMPTZ NOT NULL,
    clock_out_at TIMESTAMPTZ NULL CHECK (clock_out_at IS NULL OR clock_out_at > clock_in_at),
    break_minutes SMALLINT NOT NULL DEFAULT 0 CHECK (break_minutes >= 0),
    requested_clock_in_at TIMESTAMPTZ NULL,
    requested_clock_out_at TIMESTAMPTZ NULL,
    deviation_comment TEXT NULL,
    manager_note TEXT NULL,
    status TEXT NOT NULL CHECK (status IN ('REGISTRERET', 'AFVENTER_GODKENDELSE', 'GODKENDT', 'AFVIST_RETUR')),
    approved_by UUID NULL REFERENCES employees(id) ON DELETE RESTRICT,
    approval_source TEXT NULL CHECK (approval_source IN ('AUTO_WITHIN_5M', 'MANAGER_APPROVED')),
    approved_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_time_entries_single_open_clockin
    ON time_entries (employee_id)
    WHERE clock_out_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_time_entries_pay_period_employee
    ON time_entries (pay_period, employee_id);

-- 30/31: time_entry_audit_logs (immutable audit log)
CREATE TABLE IF NOT EXISTS time_entry_audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    time_entry_id UUID NOT NULL REFERENCES time_entries(id) ON DELETE RESTRICT,
    actor_id UUID NULL REFERENCES employees(id) ON DELETE RESTRICT,
    action TEXT NOT NULL CHECK (action IN (
        'CLOCK_IN',
        'CLOCK_OUT_AUTO_APPROVED',
        'CLOCK_OUT_DEVIATION',
        'DEVIATION_SUBMITTED',
        'MANAGER_APPROVED',
        'MANAGER_ADJUSTED_APPROVED',
        'MANAGER_REJECTED_RETURN'
    )),
    previous_snapshot JSONB NULL,
    new_snapshot JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 31/31: payroll_exports (immutable frozen CSV snapshot per pay_period)
CREATE TABLE IF NOT EXISTS payroll_exports (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pay_period TEXT NOT NULL UNIQUE CHECK (pay_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    exported_by UUID NOT NULL REFERENCES employees(id) ON DELETE RESTRICT,
    employee_count INTEGER NOT NULL,
    total_gross_dkk NUMERIC(12,2) NOT NULL,
    csv_content TEXT NOT NULL,
    csv_sha256 TEXT NOT NULL,
    exported_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
