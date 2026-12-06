"""Idempotent Frederiksberg Centret store seed runner for PostgreSQL 17.

Layer 3 (data) ONLY: zero imports from bodyshift.business or bodyshift.presentation,
and zero hardcoded credentials (demo password is supplied via SEED_DEV_PASSWORD;
when empty, operational demo seeding is cleanly skipped for production safety).
"""

from __future__ import annotations

import calendar
import json
import logging
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from psycopg_pool import ConnectionPool
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from bodyshift.data.db import run_db_operation

logger = logging.getLogger(__name__)

SEED_NAMESPACE = UUID("6b8b4567-2c3d-4e5f-8a9b-0c1d2e3f4a5b")

DANISH_MONTHS = {
    1: "Januar",
    2: "Februar",
    3: "Marts",
    4: "April",
    5: "Maj",
    6: "Juni",
    7: "Juli",
    8: "August",
    9: "September",
    10: "Oktober",
    11: "November",
    12: "December",
}

_PASSWORD_HASHER = PasswordHash((Argon2Hasher(),))


def _seed_uuid(key: str) -> UUID:
    return uuid5(SEED_NAMESPACE, key)


def _easter_sunday(year: int) -> date:
    """Compute Gregorian Easter Sunday (Meeus/Jones/Butcher algorithm)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    el = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * el) // 451
    month = (h + el - 7 * m + 114) // 31
    day = ((h + el - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _is_closed_danish_holiday(day: date) -> bool:
    """Return True on the 12 Danish closed retail holidays (excluding Store Bededag)."""
    if (day.month, day.day) in {(1, 1), (6, 5), (12, 24), (12, 25), (12, 26)}:
        return True
    easter = _easter_sunday(day.year)
    easter_holidays = {
        easter - timedelta(days=3),  # Skærtorsdag
        easter - timedelta(days=2),  # Langfredag
        easter,  # Påskedag
        easter + timedelta(days=1),  # 2. Påskedag
        easter + timedelta(days=39),  # Kristi Himmelfartsdag
        easter + timedelta(days=49),  # Pinsedag
        easter + timedelta(days=50),  # 2. Pinsedag
    }
    return day in easter_holidays


def _is_new_years_eve(day: date) -> bool:
    return day.month == 12 and day.day == 31


def _month_bounds(anchor: date) -> tuple[date, date]:
    last_day = calendar.monthrange(anchor.year, anchor.month)[1]
    return date(anchor.year, anchor.month, 1), date(anchor.year, anchor.month, last_day)


def _next_month_bounds(anchor: date) -> tuple[date, date]:
    if anchor.month == 12:
        nxt = date(anchor.year + 1, 1, 1)
    else:
        nxt = date(anchor.year, anchor.month + 1, 1)
    return _month_bounds(nxt)


def _local_dt(local_day: date, clock: time, tz: ZoneInfo) -> datetime:
    return datetime.combine(local_day, clock, tzinfo=tz).astimezone(UTC)


def _first_open_weekday(start: date, end: date) -> date:
    """Return the first open non-holiday weekday (Mon-Fri) within [start, end]."""
    cursor = start
    while cursor <= end:
        if cursor.weekday() < 5 and not _is_closed_danish_holiday(cursor) and not _is_new_years_eve(
            cursor
        ):
            return cursor
        cursor += timedelta(days=1)
    return start


def _prev_open_day(before_day: date) -> date:
    """Return the most recent open non-holiday day strictly before `before_day`."""
    cursor = before_day - timedelta(days=1)
    while _is_closed_danish_holiday(cursor):
        cursor -= timedelta(days=1)
    return cursor


def _seed_base_configuration(
    cur: Any,
    *,
    store_timezone: str,
) -> tuple[dict[str, UUID], bool]:
    """Ensure singleton store settings, opening hours, shift types, and group chat.

    Returns `(shift_type_ids, is_fresh_store)` where `is_fresh_store` is True only
    when `store_settings` singleton row `id = 1` did not previously exist.
    """
    cur.execute(
        """
        INSERT INTO store_settings (
            id,
            store_name,
            timezone,
            supplement_evening_dkk,
            supplement_saturday_dkk,
            supplement_sunday_holiday_dkk,
            weekly_wage_budget_dkk
        )
        VALUES (
            1,
            'The Body Shop – Frederiksberg Centret',
            %s,
            29.00,
            52.00,
            58.00,
            28500.00
        )
        ON CONFLICT (id) DO NOTHING
        RETURNING id
        """,
        (store_timezone,),
    )
    is_fresh_store = cur.fetchone() is not None

    opening_hours = [
        (0, True, time(10, 0), time(19, 0), True),
        (1, True, time(10, 0), time(19, 0), True),
        (2, True, time(10, 0), time(19, 0), True),
        (3, True, time(10, 0), time(19, 0), True),
        (4, True, time(10, 0), time(19, 0), True),
        (5, True, time(10, 0), time(16, 30), True),
        (6, True, time(10, 0), time(16, 30), True),
    ]
    for weekday, is_open, opens_at, closes_at, closed_on_holidays in opening_hours:
        cur.execute(
            """
            INSERT INTO store_opening_hours (
                weekday, is_open, opens_at, closes_at, closed_on_public_holidays
            )
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (weekday) DO NOTHING
            """,
            (weekday, is_open, opens_at, closes_at, closed_on_holidays),
        )

    shift_type_specs = [
        (_seed_uuid("shift_type:AABNEVAGT"), "AABNEVAGT", "Åbnevagt", "#1B5E20", 1),
        (_seed_uuid("shift_type:MELLEMVAGT"), "MELLEMVAGT", "Mellemvagt", "#0277BD", 2),
        (_seed_uuid("shift_type:LUKKEVAGT"), "LUKKEVAGT", "Lukkevagt", "#6A1B9A", 3),
        (
            _seed_uuid("shift_type:VAREOPFYLDNING"),
            "VAREOPFYLDNING",
            "Vareopfyldning",
            "#EF6C00",
            4,
        ),
    ]
    shift_type_ids: dict[str, UUID] = {}
    for st_id, code, name_da, color_hex, sort_order in shift_type_specs:
        cur.execute(
            """
            INSERT INTO shift_types (id, code, name_da, color_hex, sort_order)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (code) DO NOTHING
            """,
            (st_id, code, name_da, color_hex, sort_order),
        )
        cur.execute("SELECT id FROM shift_types WHERE code = %s", (code,))
        row = cur.fetchone()
        shift_type_ids[code] = row["id"]

    # Seed default checklist templates ONLY on fresh initial store creation so
    # subsequent restarts never resurrect items deleted by Butikschef (US-17).
    if is_fresh_store:
        checklist_specs = [
            ("AABNEVAGT", 1, "Slå alarm fra, tænd lys og klargør indgangsparti"),
            ("AABNEVAGT", 2, "Optæl kassebeholdning og start kassesystem"),
            ("AABNEVAGT", 3, "Tjek testers og aktuelle kampagneskilte i butikken"),
            ("LUKKEVAGT", 1, "Afslut dankortterminal og optæl dagens kasse"),
            ("LUKKEVAGT", 2, "Rengør testers og fyld op ved kassedisken"),
            ("LUKKEVAGT", 3, "Sluk belysning, lås bagdør og aktiver butiksalarm"),
            ("VAREOPFYLDNING", 1, "Modtag levering fra centrallager og tjek følgeseddel"),
            ("VAREOPFYLDNING", 2, "Sæt varer på hylder efter FIFO og ryd pap på lageret"),
        ]
        for code, sort_order, text_da in checklist_specs:
            item_id = _seed_uuid(f"checklist:{code}:{sort_order}")
            cur.execute(
                """
                INSERT INTO checklist_templates (id, shift_type_id, item_text_da, sort_order)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (item_id, shift_type_ids[code], text_da, sort_order),
            )

    store_group_id = _seed_uuid("chat_thread:STORE_GROUP")
    cur.execute(
        """
        INSERT INTO chat_threads (id, thread_type, title)
        VALUES (%s, 'STORE_GROUP', 'Butiksgruppe – Frederiksberg Centret')
        ON CONFLICT (id) DO NOTHING
        """,
        (store_group_id,),
    )

    return shift_type_ids, is_fresh_store


def _seed_operational_demo_data(
    cur: Any,
    *,
    shift_type_ids: dict[str, UUID],
    seed_dev_password: str,
    store_timezone: str,
    anchor_today: date | None,
) -> None:
    """Populate demo accounts, schedules, shifts, swap, chat, announcement, and time entries."""
    tz = ZoneInfo(store_timezone)
    if anchor_today is None:
        now_utc = datetime.now(UTC)
        today = now_utc.astimezone(tz).date()
    else:
        today = anchor_today
        now_utc = datetime.combine(today, time(12, 0), tzinfo=tz).astimezone(UTC)

    password_hash = _PASSWORD_HASHER.hash(seed_dev_password)

    # 1 Butikschef (37t) + 8 Butiksmedarbejdere (2×37t, 2×20t, 3×15t, 1×12t) = 9 staff (T158)
    employees_spec = [
        (
            "anna",
            "Anna Jacobsen",
            "anna@bodyshift.dk",
            "BUTIKSCHEF",
            Decimal("37.0"),
            Decimal("225.00"),
            ("AABNE_LUKKEANSVARLIG", "ERFAREN"),
        ),
        (
            "maja",
            "Maja Sørensen",
            "maja@bodyshift.dk",
            "BUTIKSMEDARBEJDER",
            Decimal("37.0"),
            Decimal("172.00"),
            ("AABNE_LUKKEANSVARLIG", "ERFAREN"),
        ),
        (
            "camilla",
            "Camilla Lind",
            "camilla@bodyshift.dk",
            "BUTIKSMEDARBEJDER",
            Decimal("37.0"),
            Decimal("172.00"),
            ("AABNE_LUKKEANSVARLIG", "ERFAREN"),
        ),
        (
            "jasmina",
            "Jasmina El-Khoury",
            "jasmina@bodyshift.dk",
            "BUTIKSMEDARBEJDER",
            Decimal("20.0"),
            Decimal("168.00"),
            ("AABNE_LUKKEANSVARLIG", "ERFAREN"),
        ),
        (
            "emilie",
            "Emilie Krogh",
            "emilie@bodyshift.dk",
            "BUTIKSMEDARBEJDER",
            Decimal("20.0"),
            Decimal("165.00"),
            ("AABNE_LUKKEANSVARLIG", "ERFAREN"),
        ),
        (
            "freja",
            "Freja Lindholm",
            "freja@bodyshift.dk",
            "BUTIKSMEDARBEJDER",
            Decimal("15.0"),
            Decimal("155.00"),
            ("ERFAREN",),
        ),
        (
            "laura",
            "Laura Bjerre",
            "laura@bodyshift.dk",
            "BUTIKSMEDARBEJDER",
            Decimal("15.0"),
            Decimal("155.00"),
            ("ERFAREN",),
        ),
        (
            "nadia",
            "Nadia Vestergaard",
            "nadia@bodyshift.dk",
            "BUTIKSMEDARBEJDER",
            Decimal("15.0"),
            Decimal("152.00"),
            ("ERFAREN",),
        ),
        (
            "sofie",
            "Sofie Nørgaard",
            "sofie@bodyshift.dk",
            "BUTIKSMEDARBEJDER",
            Decimal("12.0"),
            Decimal("145.00"),
            ("NYANSAT",),
        ),
    ]

    emp_ids: dict[str, UUID] = {}
    for slug, full_name, email, role, hours, wage, competencies in employees_spec:
        emp_id = _seed_uuid(f"employee:{slug}")
        emp_ids[slug] = emp_id
        calendar_token = f"seed-cal-{_seed_uuid(f'cal:{slug}').hex}"
        cur.execute(
            """
            INSERT INTO employees (
                id,
                full_name,
                email,
                password_hash,
                role,
                contract_weekly_hours,
                hourly_wage_dkk,
                is_active,
                must_change_password,
                calendar_token
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, TRUE, FALSE, %s)
            """,
            (emp_id, full_name, email, password_hash, role, hours, wage, calendar_token),
        )
        for comp in competencies:
            cur.execute(
                """
                INSERT INTO employee_competencies (employee_id, competency)
                VALUES (%s, %s)
                """,
                (emp_id, comp),
            )
        cur.execute(
            """
            INSERT INTO notification_preferences (
                employee_id,
                mute_group_chat,
                quiet_on_days_off,
                receive_critical_shift_alerts,
                web_push_enabled
            )
            VALUES (%s, FALSE, TRUE, TRUE, TRUE)
            """,
            (emp_id,),
        )

    # Store group chat membership + welcome message
    store_group_id = _seed_uuid("chat_thread:STORE_GROUP")
    for emp_id in emp_ids.values():
        cur.execute(
            """
            INSERT INTO chat_thread_members (thread_id, employee_id)
            VALUES (%s, %s)
            ON CONFLICT (thread_id, employee_id) DO NOTHING
            """,
            (store_group_id, emp_id),
        )
    cur.execute(
        """
        INSERT INTO chat_messages (id, thread_id, sender_id, body, message_kind)
        VALUES (%s, %s, %s, %s, 'TEXT')
        """,
        (
            _seed_uuid("chat_msg:store_group:welcome"),
            store_group_id,
            emp_ids["anna"],
            (
                "Velkommen til BodyShift! Her finder I den officielle vagtplan, "
                "kan bytte vagter og skrive sammen uden at bruge privat WhatsApp."
            ),
        ),
    )

    # Current-month published planning period & schedule (UDGIVET)
    curr_start, curr_end = _month_bounds(today)
    curr_label = f"{DANISH_MONTHS[curr_start.month]} {curr_start.year}"
    curr_period_id = _seed_uuid(f"planning_period:{curr_start.isoformat()}")
    curr_schedule_id = _seed_uuid(f"schedule:{curr_start.isoformat()}")
    published_at = min(now_utc - timedelta(days=2), _local_dt(curr_start, time(9, 0), tz))

    cur.execute(
        """
        INSERT INTO planning_periods (
            id, name, start_date, end_date, wish_deadline_at, status, created_by
        )
        VALUES (%s, %s, %s, %s, %s, 'PUBLISHED', %s)
        """,
        (
            curr_period_id,
            curr_label,
            curr_start,
            curr_end,
            _local_dt(curr_start - timedelta(days=14), time(20, 0), tz),
            emp_ids["anna"],
        ),
    )
    cur.execute(
        """
        INSERT INTO schedules (
            id, planning_period_id, name, start_date, end_date, status, published_at, published_by
        )
        VALUES (%s, %s, %s, %s, %s, 'UDGIVET', %s, %s)
        """,
        (
            curr_schedule_id,
            curr_period_id,
            f"Vagtplan – {curr_label}",
            curr_start,
            curr_end,
            published_at,
            emp_ids["anna"],
        ),
    )

    curr_past_shifts: list[tuple[str, date, UUID, datetime, datetime, int]] = []

    def _insert_shift(
        key: str,
        schedule_id: UUID,
        shift_type_code: str,
        emp_slug: str | None,
        local_day: date,
        start_t: time,
        end_t: time,
        break_minutes: int,
        notes: str | None = None,
    ) -> tuple[UUID, datetime, datetime]:
        sid = _seed_uuid(key)
        starts_at = _local_dt(local_day, start_t, tz)
        ends_at = _local_dt(local_day, end_t, tz)
        cur.execute(
            """
            INSERT INTO shifts (
                id,
                schedule_id,
                shift_type_id,
                employee_id,
                local_date,
                starts_at,
                ends_at,
                break_minutes,
                open_status,
                is_sick_reported,
                version,
                notes
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'NONE', FALSE, 1, %s)
            """,
            (
                sid,
                schedule_id,
                shift_type_ids[shift_type_code],
                emp_ids[emp_slug] if emp_slug is not None else None,
                local_day,
                starts_at,
                ends_at,
                break_minutes,
                notes,
            ),
        )
        if schedule_id == curr_schedule_id and local_day < today and emp_slug is not None:
            curr_past_shifts.append(
                (emp_slug, local_day, sid, starts_at, ends_at, break_minutes)
            )
        return sid, starts_at, ends_at

    # Build list of open non-holiday days in current month
    open_curr_days: list[date] = []
    cursor = curr_start
    while cursor <= curr_end:
        if not _is_closed_danish_holiday(cursor):
            open_curr_days.append(cursor)
        cursor += timedelta(days=1)

    past_open_day = _prev_open_day(today)
    past_in_curr_month = past_open_day >= curr_start and past_open_day in open_curr_days

    future_open_days = [d for d in open_curr_days if d > today]
    # Prefer an open day 3-7 days ahead for the pending swap; fall back to next open or today
    day_swap: date | None = None
    for d in future_open_days:
        if (d - today).days >= 3:
            day_swap = d
            break
    if day_swap is None and future_open_days:
        day_swap = future_open_days[-1]
    if day_swap is None:
        day_swap = today if today in open_curr_days else open_curr_days[-1]

    # Seed rule-compliant shifts across ALL open non-holiday days of the current month (T165)
    contract_minutes_by_slug: dict[str, int] = {
        slug: int(hours * 60) for slug, _, _, _, hours, _, _ in employees_spec
    }
    keyholder_slugs = ("maja", "camilla", "jasmina", "emilie")
    experienced_staff_slugs = ("freja", "laura", "nadia", "jasmina", "emilie", "maja", "camilla")
    support_staff_slugs = ("freja", "laura", "nadia", "sofie", "jasmina", "emilie")

    worked_dates: dict[str, set[date]] = {slug: set() for slug in emp_ids}
    weekly_minutes: dict[tuple[str, int, int], int] = {}
    weekly_days: dict[tuple[str, int, int], int] = {}
    total_minutes: dict[str, int] = {slug: 0 for slug in emp_ids}

    def _consecutive_streak_if_added(slug: str, day: date) -> int:
        streak = 1
        back = day - timedelta(days=1)
        while back in worked_dates[slug]:
            streak += 1
            back -= timedelta(days=1)
        fwd = day + timedelta(days=1)
        while fwd in worked_dates[slug]:
            streak += 1
            fwd += timedelta(days=1)
        return streak

    def _can_assign(
        slug: str,
        day: date,
        net_minutes: int,
        assigned_today: set[str],
        *,
        enforce_ft_weekend_cadence: bool = True,
        enforce_soft_cap: bool = True,
    ) -> bool:
        if slug in assigned_today:
            return False
        # Keep Jasmina completely free on day_swap so the seeded Freja->Jasmina handover is valid
        if day == day_swap and slug == "jasmina":
            return False
        # Reserve a guaranteed rest day before forced demo anchor shifts
        if (
            past_in_curr_month
            and slug in ("jasmina", "freja")
            and day == past_open_day - timedelta(days=1)
        ):
            return False
        if slug == "freja":
            rest_before_swap = (
                day_swap - timedelta(days=2)
                if (past_in_curr_month and day_swap - timedelta(days=1) == past_open_day)
                else day_swap - timedelta(days=1)
            )
            if day == rest_before_swap:
                return False
        if _consecutive_streak_if_added(slug, day) >= 6:
            return False
        iso_year, iso_week, _ = day.isocalendar()
        wk_key = (slug, iso_year, iso_week)
        if weekly_days.get(wk_key, 0) >= 5:
            return False
        current_wk_mins = weekly_minutes.get(wk_key, 0)
        # Hard labour-law ceiling well below 48h/week
        if current_wk_mins + net_minutes > 44 * 60:
            return False
        if enforce_ft_weekend_cadence and day.weekday() >= 5:
            if slug == "maja" and (iso_week % 3) != 0:
                return False
            if slug == "camilla" and (iso_week % 3) != 1:
                return False
        if enforce_soft_cap:
            target = contract_minutes_by_slug[slug]
            if current_wk_mins + net_minutes > target + 90:
                return False
        return True

    def _record_assignment(
        slug: str,
        day: date,
        net_minutes: int,
        assigned_today: set[str],
    ) -> None:
        assigned_today.add(slug)
        worked_dates[slug].add(day)
        iso_year, iso_week, _ = day.isocalendar()
        wk_key = (slug, iso_year, iso_week)
        weekly_minutes[wk_key] = weekly_minutes.get(wk_key, 0) + net_minutes
        weekly_days[wk_key] = weekly_days.get(wk_key, 0) + 1
        total_minutes[slug] += net_minutes

    def _pick_employee(
        candidates: tuple[str, ...],
        day: date,
        net_minutes: int,
        assigned_today: set[str],
        *,
        fallback_candidates: tuple[str, ...] = ("maja", "camilla", "jasmina", "emilie"),
    ) -> str:
        iso_year, iso_week, _ = day.isocalendar()

        def _score(slug: str) -> tuple[float, int, int, int]:
            wk_mins = weekly_minutes.get((slug, iso_year, iso_week), 0)
            target = max(1, contract_minutes_by_slug[slug])
            return (
                wk_mins / target,
                weekly_days.get((slug, iso_year, iso_week), 0),
                total_minutes[slug],
                candidates.index(slug) if slug in candidates else 99,
            )

        for enforce_cadence, enforce_soft in (
            (True, True),
            (True, False),
            (False, False),
        ):
            pool_cands = [
                slug
                for slug in candidates
                if _can_assign(
                    slug,
                    day,
                    net_minutes,
                    assigned_today,
                    enforce_ft_weekend_cadence=enforce_cadence,
                    enforce_soft_cap=enforce_soft,
                )
            ]
            if pool_cands:
                pool_cands.sort(key=_score)
                return pool_cands[0]

        for slug in fallback_candidates:
            if _can_assign(
                slug,
                day,
                net_minutes,
                assigned_today,
                enforce_ft_weekend_cadence=False,
                enforce_soft_cap=False,
            ):
                return slug
        return fallback_candidates[0]

    jasmina_time_shift: tuple[UUID | None, datetime, datetime] | None = None
    freja_time_shift: tuple[UUID | None, datetime, datetime] | None = None
    freja_swap_shift: tuple[UUID, datetime, datetime] | None = None
    stock_seeded = False

    for d in open_curr_days:
        assigned_today: set[str] = set()

        if _is_new_years_eve(d):
            # Reduced retail opening hours on 31 Dec: 10:00-14:00 (min 2 staff + keyholder)
            opener = (
                "jasmina"
                if (d == past_open_day and d != day_swap)
                else _pick_employee(keyholder_slugs, d, 270, assigned_today)
            )
            _record_assignment(opener, d, 270, assigned_today)
            s_open = _insert_shift(
                f"shift:curr:{d.isoformat()}:nye_open",
                curr_schedule_id,
                "AABNEVAGT",
                opener,
                d,
                time(9, 45),
                time(14, 15),
                0,
                "Nytårsaftensdag (åbent 10:00–14:00)",
            )
            if d == past_open_day and opener == "jasmina":
                jasmina_time_shift = s_open

            if d == day_swap:
                if d == today:
                    # Ensure 2-person coverage 10:00-14:00 + post-noon swap shift for Freja
                    mid_sup = _pick_employee(
                        ("laura", "nadia", "emilie", "maja", "camilla"),
                        d,
                        240,
                        assigned_today,
                    )
                    _record_assignment(mid_sup, d, 240, assigned_today)
                    _insert_shift(
                        f"shift:curr:{d.isoformat()}:nye_mid",
                        curr_schedule_id,
                        "MELLEMVAGT",
                        mid_sup,
                        d,
                        time(10, 0),
                        time(14, 0),
                        0,
                        "Nytårsaftensdag kundeservice",
                    )
                    _record_assignment("freja", d, 90, assigned_today)
                    freja_swap_shift = _insert_shift(
                        f"shift:curr:{d.isoformat()}:nye_freja_swap",
                        curr_schedule_id,
                        "MELLEMVAGT",
                        "freja",
                        d,
                        time(12, 30),
                        time(14, 0),
                        0,
                        "Nytårsvagt (anmodet byttet)",
                    )
                else:
                    _record_assignment("freja", d, 240, assigned_today)
                    freja_swap_shift = _insert_shift(
                        f"shift:curr:{d.isoformat()}:nye_freja_swap",
                        curr_schedule_id,
                        "MELLEMVAGT",
                        "freja",
                        d,
                        time(10, 0),
                        time(14, 0),
                        0,
                        "Nytårsvagt (anmodet byttet)",
                    )
            elif d == past_open_day:
                _record_assignment("freja", d, 240, assigned_today)
                freja_time_shift = _insert_shift(
                    f"shift:curr:{d.isoformat()}:nye_freja_mid",
                    curr_schedule_id,
                    "MELLEMVAGT",
                    "freja",
                    d,
                    time(10, 0),
                    time(14, 0),
                    0,
                    "Nytårsaftensdag kundeservice",
                )
            else:
                mid_emp = _pick_employee(support_staff_slugs, d, 240, assigned_today)
                _record_assignment(mid_emp, d, 240, assigned_today)
                _insert_shift(
                    f"shift:curr:{d.isoformat()}:nye_mid",
                    curr_schedule_id,
                    "MELLEMVAGT",
                    mid_emp,
                    d,
                    time(10, 0),
                    time(14, 0),
                    0,
                    "Nytårsaftensdag kundeservice",
                )
            continue

        is_weekend = d.weekday() >= 5
        if is_weekend:
            # Sat/Sun opening hours: 10:00-16:30 (min 2 staff simultaneously + keyholder)
            if d == past_open_day and d != day_swap:
                opener = "jasmina"
            else:
                opener = _pick_employee(
                    ("jasmina", "emilie", "maja", "camilla"),
                    d,
                    390,
                    assigned_today,
                )
            _record_assignment(opener, d, 390, assigned_today)
            s_open = _insert_shift(
                f"shift:curr:{d.isoformat()}:open",
                curr_schedule_id,
                "AABNEVAGT",
                opener,
                d,
                time(9, 45),
                time(16, 45),
                30,
                "Weekendåbning og lukning",
            )
            if d == past_open_day and opener == "jasmina":
                jasmina_time_shift = s_open

            if d == past_open_day:
                # 2nd full-window closer + Freja 5h mid shift (0m break for seeded time entry)
                closer = _pick_employee(
                    ("laura", "nadia", "emilie", "maja", "camilla"),
                    d,
                    375,
                    assigned_today,
                )
                _record_assignment(closer, d, 375, assigned_today)
                _insert_shift(
                    f"shift:curr:{d.isoformat()}:close",
                    curr_schedule_id,
                    "LUKKEVAGT",
                    closer,
                    d,
                    time(10, 0),
                    time(16, 45),
                    30,
                    "Weekend lukkevagt",
                )
                _record_assignment("freja", d, 300, assigned_today)
                freja_time_shift = _insert_shift(
                    f"shift:curr:{d.isoformat()}:mid",
                    curr_schedule_id,
                    "MELLEMVAGT",
                    "freja",
                    d,
                    time(11, 0),
                    time(16, 0),
                    0,
                    "Weekend kundeservice",
                )
            elif d == day_swap:
                if d == today:
                    closer = _pick_employee(
                        ("laura", "nadia", "emilie", "maja", "camilla"),
                        d,
                        375,
                        assigned_today,
                    )
                    _record_assignment(closer, d, 375, assigned_today)
                    _insert_shift(
                        f"shift:curr:{d.isoformat()}:close",
                        curr_schedule_id,
                        "LUKKEVAGT",
                        closer,
                        d,
                        time(10, 0),
                        time(16, 45),
                        30,
                        "Weekend lukkevagt",
                    )
                    _record_assignment("freja", d, 240, assigned_today)
                    freja_swap_shift = _insert_shift(
                        f"shift:curr:{d.isoformat()}:freja_swap",
                        curr_schedule_id,
                        "MELLEMVAGT",
                        "freja",
                        d,
                        time(12, 30),
                        time(16, 30),
                        0,
                        "Weekendvagt (anmodet byttet)",
                    )
                else:
                    _record_assignment("freja", d, 375, assigned_today)
                    freja_swap_shift = _insert_shift(
                        f"shift:curr:{d.isoformat()}:freja_swap",
                        curr_schedule_id,
                        "LUKKEVAGT",
                        "freja",
                        d,
                        time(10, 0),
                        time(16, 45),
                        30,
                        "Weekendvagt (anmodet byttet)",
                    )
            else:
                closer = _pick_employee(
                    experienced_staff_slugs,
                    d,
                    375,
                    assigned_today,
                )
                _record_assignment(closer, d, 375, assigned_today)
                _insert_shift(
                    f"shift:curr:{d.isoformat()}:close",
                    curr_schedule_id,
                    "LUKKEVAGT",
                    closer,
                    d,
                    time(10, 0),
                    time(16, 45),
                    30,
                    "Weekend lukkevagt",
                )
        else:
            # Weekday Mon-Fri opening hours: 10:00-19:00
            # 4 shifts guarantee >= 2 staff continuously 10:00-19:00, opening+closing keyholders,
            # and 100% experienced supervision for any NYANSAT support shift.
            if d == past_open_day and d != day_swap:
                opener = "jasmina"
            else:
                opener = _pick_employee(keyholder_slugs, d, 450, assigned_today)
            opener_is_ft = opener in ("maja", "camilla")
            opener_end = time(17, 45) if opener_is_ft else time(15, 45)
            opener_net = 450 if opener_is_ft else 330
            _record_assignment(opener, d, opener_net, assigned_today)
            s_open = _insert_shift(
                f"shift:curr:{d.isoformat()}:open",
                curr_schedule_id,
                "AABNEVAGT",
                opener,
                d,
                time(9, 45),
                opener_end,
                30,
                "Åbneansvarlig",
            )
            if d == past_open_day and opener == "jasmina":
                jasmina_time_shift = s_open

            closer = _pick_employee(keyholder_slugs, d, 450, assigned_today)
            closer_is_ft = closer in ("maja", "camilla")
            closer_start = time(11, 15) if closer_is_ft else time(13, 15)
            closer_net = 450 if closer_is_ft else 330
            _record_assignment(closer, d, closer_net, assigned_today)
            _insert_shift(
                f"shift:curr:{d.isoformat()}:close",
                curr_schedule_id,
                "LUKKEVAGT",
                closer,
                d,
                closer_start,
                time(19, 15),
                30,
                "Lukkeansvarlig",
            )

            # Reserve Freja for afternoon shift on past_open_day or day_swap
            morning_cands = (
                tuple(s for s in support_staff_slugs if s != "freja")
                if d in (past_open_day, day_swap)
                else support_staff_slugs
            )
            morning_sup = _pick_employee(morning_cands, d, 270, assigned_today)
            _record_assignment(morning_sup, d, 270, assigned_today)
            _insert_shift(
                f"shift:curr:{d.isoformat()}:mid_am",
                curr_schedule_id,
                "MELLEMVAGT",
                morning_sup,
                d,
                time(10, 0),
                time(14, 30),
                0,
                (
                    "Oplæring på gulvet sammen med erfaren kollega"
                    if morning_sup == "sofie"
                    else "Formiddagsbemanding"
                ),
            )

            if d == past_open_day:
                _record_assignment("freja", d, 270, assigned_today)
                freja_time_shift = _insert_shift(
                    f"shift:curr:{d.isoformat()}:freja_mid",
                    curr_schedule_id,
                    "MELLEMVAGT",
                    "freja",
                    d,
                    time(14, 30),
                    time(19, 0),
                    0,
                    "Eftermiddagsbemanding",
                )
            elif d == day_swap:
                _record_assignment("freja", d, 270, assigned_today)
                freja_swap_shift = _insert_shift(
                    f"shift:curr:{d.isoformat()}:freja_swap",
                    curr_schedule_id,
                    "MELLEMVAGT",
                    "freja",
                    d,
                    time(14, 30),
                    time(19, 0),
                    0,
                    "Eftermiddagsvagt (anmodet byttet)",
                )
            else:
                afternoon_sup = _pick_employee(support_staff_slugs, d, 270, assigned_today)
                _record_assignment(afternoon_sup, d, 270, assigned_today)
                _insert_shift(
                    f"shift:curr:{d.isoformat()}:mid_pm",
                    curr_schedule_id,
                    "MELLEMVAGT",
                    afternoon_sup,
                    d,
                    time(14, 30),
                    time(19, 0),
                    0,
                    (
                        "Oplæring på gulvet sammen med erfaren kollega"
                        if afternoon_sup == "sofie"
                        else "Eftermiddagsbemanding"
                    ),
                )

            # Seed one VAREOPFYLDNING shift for a keyholder floor worker (never Butikschef, T167)
            if not stock_seeded and d >= today:
                stock_cands = [
                    slug
                    for slug in keyholder_slugs
                    if _can_assign(
                        slug,
                        d,
                        240,
                        assigned_today,
                        enforce_ft_weekend_cadence=False,
                        enforce_soft_cap=False,
                    )
                ]
                if stock_cands:
                    stock_emp = stock_cands[0]
                    _record_assignment(stock_emp, d, 240, assigned_today)
                    _insert_shift(
                        f"shift:curr:{d.isoformat()}:stock",
                        curr_schedule_id,
                        "VAREOPFYLDNING",
                        stock_emp,
                        d,
                        time(8, 0),
                        time(12, 0),
                        0,
                        "Varelevering fra The Body Shop centrallager",
                    )
                    stock_seeded = True

    assert freja_swap_shift is not None

    # Next-month OPEN_FOR_WISHES planning period + KLADDE draft schedule + Freja CBS unavailability
    next_start, next_end = _next_month_bounds(today)
    next_label = f"{DANISH_MONTHS[next_start.month]} {next_start.year}"
    next_period_id = _seed_uuid(f"planning_period:{next_start.isoformat()}")
    next_schedule_id = _seed_uuid(f"schedule:{next_start.isoformat()}")

    day_before_next_month = next_start - timedelta(days=1)
    if today < day_before_next_month:
        deadline_day = min(today + timedelta(days=10), day_before_next_month)
        wish_deadline_at = _local_dt(deadline_day, time(20, 0), tz)
    else:
        # On the final day of the month, keep deadline strictly before next_start and >= now
        wish_deadline_at = _local_dt(today, time(23, 59), tz)

    cur.execute(
        """
        INSERT INTO planning_periods (
            id, name, start_date, end_date, wish_deadline_at, status, created_by
        )
        VALUES (%s, %s, %s, %s, %s, 'OPEN_FOR_WISHES', %s)
        """,
        (
            next_period_id,
            next_label,
            next_start,
            next_end,
            wish_deadline_at,
            emp_ids["anna"],
        ),
    )
    cur.execute(
        """
        INSERT INTO schedules (
            id, planning_period_id, name, start_date, end_date, status
        )
        VALUES (%s, %s, %s, %s, %s, 'KLADDE')
        """,
        (
            next_schedule_id,
            next_period_id,
            f"Vagtplankladde – {next_label}",
            next_start,
            next_end,
        ),
    )

    # Seed two initial draft shifts on the first open non-holiday weekday of next month
    draft_day = _first_open_weekday(next_start, next_end)
    _insert_shift(
        f"shift:draft:{draft_day.isoformat()}:open",
        next_schedule_id,
        "AABNEVAGT",
        "maja",
        draft_day,
        time(9, 45),
        time(15, 45),
        30,
        "Kladde – åbnevagt",
    )
    _insert_shift(
        f"shift:draft:{draft_day.isoformat()}:close",
        next_schedule_id,
        "LUKKEVAGT",
        "jasmina",
        draft_day,
        time(13, 15),
        time(19, 15),
        30,
        "Kladde – lukkevagt",
    )

    # Freja CBS exam unavailability in next month's open planning period (non-holiday weekday)
    exam_day = _first_open_weekday(next_start + timedelta(days=7), next_end)
    cur.execute(
        """
        INSERT INTO unavailability_records (
            id,
            employee_id,
            planning_period_id,
            record_type,
            starts_at,
            ends_at,
            status,
            note,
            recorded_by
        )
        VALUES (%s, %s, %s, 'UTILGAENGELIGHED', %s, %s, 'REGISTRERET', %s, %s)
        """,
        (
            _seed_uuid("unavailability:freja:cbs_exam"),
            emp_ids["freja"],
            next_period_id,
            _local_dt(exam_day, time(8, 0), tz),
            _local_dt(exam_day, time(18, 0), tz),
            "CBS eksamen i Erhvervsøkonomi",
            emp_ids["freja"],
        ),
    )

    # Sample pending vacation wish for Maja (US-03 / US-09)
    vac_start = next_start + timedelta(days=14)
    vac_end = min(next_end, vac_start + timedelta(days=2))
    cur.execute(
        """
        INSERT INTO unavailability_records (
            id,
            employee_id,
            planning_period_id,
            record_type,
            starts_at,
            ends_at,
            status,
            note,
            recorded_by
        )
        VALUES (%s, %s, %s, 'FERIEOENSKE', %s, %s, 'AFVENTER', %s, %s)
        """,
        (
            _seed_uuid("unavailability:maja:vacation_wish"),
            emp_ids["maja"],
            next_period_id,
            _local_dt(vac_start, time(0, 0), tz),
            _local_dt(vac_end, time(23, 59), tz),
            "Forlænget weekend med familien",
            emp_ids["maja"],
        ),
    )

    # Sample pending swap request (AFVENTER_CHEF) + contextual SHIFT chat thread
    swap_shift_id, swap_starts_at, _swap_ends_at = freja_swap_shift
    swap_expires_at = max(swap_starts_at, now_utc + timedelta(hours=1))
    swap_id = _seed_uuid("swap_request:freja_to_jasmina")
    cur.execute(
        """
        INSERT INTO swap_requests (
            id,
            request_type,
            source_shift_id,
            requester_id,
            target_employee_id,
            status,
            note,
            expires_at,
            colleague_responded_at
        )
        VALUES (%s, 'DIRECT_HANDOVER', %s, %s, %s, 'AFVENTER_CHEF', %s, %s, %s)
        """,
        (
            swap_id,
            swap_shift_id,
            emp_ids["freja"],
            emp_ids["jasmina"],
            "Har studiegruppe på CBS – Jasmina vil gerne overtage vagten.",
            swap_expires_at,
            now_utc - timedelta(hours=1),
        ),
    )

    shift_thread_id = _seed_uuid("chat_thread:SHIFT:freja_swap")
    cur.execute(
        """
        INSERT INTO chat_threads (id, thread_type, shift_id, title)
        VALUES (%s, 'SHIFT', %s, 'Vagtchat – Eftermiddagsvagt')
        """,
        (shift_thread_id, swap_shift_id),
    )
    for member_slug in ("freja", "jasmina", "anna"):
        cur.execute(
            """
            INSERT INTO chat_thread_members (thread_id, employee_id)
            VALUES (%s, %s)
            """,
            (shift_thread_id, emp_ids[member_slug]),
        )
    cur.execute(
        """
        INSERT INTO chat_messages (id, thread_id, sender_id, body, message_kind)
        VALUES
            (%s, %s, %s, %s, 'TEXT'),
            (%s, %s, %s, %s, 'SHIFT_TAKEOVER_REQUEST')
        """,
        (
            _seed_uuid("chat_msg:shift:1"),
            shift_thread_id,
            emp_ids["freja"],
            "Hej alle, er der nogen der kan overtage min eftermiddagsvagt? Har CBS-studiegruppe.",
            _seed_uuid("chat_msg:shift:2"),
            shift_thread_id,
            emp_ids["jasmina"],
            (
                "Jeg kan godt tage vagten for dig – jeg har sendt overtagelsen "
                "til godkendelse hos Anna."
            ),
        ),
    )

    # Sample store announcement + partial read receipts (Anna & Jasmina read; others unread)
    announcement_id = _seed_uuid("announcement:campaign_1")
    cur.execute(
        """
        INSERT INTO announcements (id, title, body, target_audience, author_id)
        VALUES (%s, %s, %s, 'ALL', %s)
        """,
        (
            announcement_id,
            "Kampagneopstilling og ekstra gaveæsker ved kassen",
            (
                "Husk at sætte de nye kampagne-gaveæsker frem ved indgangen inden kl. 10:00 "
                "og bekræft venligst at beskeden er læst."
            ),
            emp_ids["anna"],
        ),
    )
    for reader_slug in ("anna", "jasmina"):
        cur.execute(
            """
            INSERT INTO announcement_read_receipts (announcement_id, employee_id)
            VALUES (%s, %s)
            """,
            (announcement_id, emp_ids[reader_slug]),
        )

    # Approved + pending-deviation time entries strictly in the past (past_open_day < today)
    pay_period = f"{past_open_day.year:04d}-{past_open_day.month:02d}"

    if jasmina_time_shift is not None and freja_time_shift is not None:
        j_shift_id, j_start, j_end = jasmina_time_shift
        f_shift_id, f_start, f_end = freja_time_shift
        j_break = 30 if int((j_end - j_start).total_seconds() // 60) >= 360 else 0
    else:
        # Day 1 of month (or after closed holidays): place completed past entries on past_open_day
        j_shift_id = None
        f_shift_id = None
        if _is_new_years_eve(past_open_day):
            j_start = _local_dt(past_open_day, time(9, 45), tz)
            j_end = _local_dt(past_open_day, time(14, 15), tz)
            j_break = 0
            f_start = _local_dt(past_open_day, time(10, 0), tz)
            f_end = _local_dt(past_open_day, time(14, 0), tz)
        elif past_open_day.weekday() >= 5:
            j_start = _local_dt(past_open_day, time(9, 45), tz)
            j_end = _local_dt(past_open_day, time(16, 45), tz)
            j_break = 30
            f_start = _local_dt(past_open_day, time(11, 0), tz)
            f_end = _local_dt(past_open_day, time(16, 0), tz)
        else:
            j_start = _local_dt(past_open_day, time(9, 45), tz)
            j_end = _local_dt(past_open_day, time(15, 45), tz)
            j_break = 30
            f_start = _local_dt(past_open_day, time(13, 30), tz)
            f_end = _local_dt(past_open_day, time(18, 30), tz)

    j_entry_id = _seed_uuid("time_entry:jasmina:approved")
    cur.execute(
        """
        INSERT INTO time_entries (
            id,
            employee_id,
            shift_id,
            pay_period,
            clock_in_at,
            clock_out_at,
            break_minutes,
            status,
            approval_source,
            approved_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, 'GODKENDT', 'AUTO_WITHIN_5M', %s)
        """,
        (j_entry_id, emp_ids["jasmina"], j_shift_id, pay_period, j_start, j_end, j_break, j_end),
    )
    cur.execute(
        """
        INSERT INTO time_entry_audit_logs (
            id, time_entry_id, actor_id, action, previous_snapshot, new_snapshot
        )
        VALUES (%s, %s, %s, 'CLOCK_OUT_AUTO_APPROVED', NULL, %s::jsonb)
        """,
        (
            _seed_uuid("time_audit:jasmina:1"),
            j_entry_id,
            emp_ids["jasmina"],
            json.dumps(
                {
                    "status": "GODKENDT",
                    "approval_source": "AUTO_WITHIN_5M",
                    "clock_in_at": j_start.isoformat(),
                    "clock_out_at": j_end.isoformat(),
                    "break_minutes": j_break,
                }
            ),
        ),
    )

    f_requested_end = f_end + timedelta(minutes=30)
    f_entry_id = _seed_uuid("time_entry:freja:pending_deviation")
    cur.execute(
        """
        INSERT INTO time_entries (
            id,
            employee_id,
            shift_id,
            pay_period,
            clock_in_at,
            clock_out_at,
            break_minutes,
            requested_clock_in_at,
            requested_clock_out_at,
            deviation_comment,
            status
        )
        VALUES (%s, %s, %s, %s, %s, %s, 0, %s, %s, %s, 'AFVENTER_GODKENDELSE')
        """,
        (
            f_entry_id,
            emp_ids["freja"],
            f_shift_id,
            pay_period,
            f_start,
            f_requested_end,
            f_start,
            f_requested_end,
            "Travlhed ved lukketid – ekstra oprydning efter kampagne",
        ),
    )
    cur.execute(
        """
        INSERT INTO time_entry_audit_logs (
            id, time_entry_id, actor_id, action, previous_snapshot, new_snapshot
        )
        VALUES (%s, %s, %s, 'DEVIATION_SUBMITTED', NULL, %s::jsonb)
        """,
        (
            _seed_uuid("time_audit:freja:1"),
            f_entry_id,
            emp_ids["freja"],
            json.dumps(
                {
                    "status": "AFVENTER_GODKENDELSE",
                    "clock_in_at": f_start.isoformat(),
                    "clock_out_at": f_requested_end.isoformat(),
                    "deviation_comment": "Travlhed ved lukketid – ekstra oprydning efter kampagne",
                }
            ),
        ),
    )

    # Enrich current-month past shifts across all 8 floor employees (T180):
    # - Most past days/shifts are auto-approved (AUTO_WITHIN_5M)
    # - Specific earlier past date(s) also contain pending deviations so *Kræver kontrol*
    #   cleanly skips fully auto-approved dates while *Alle* shows the full month's history.
    seeded_shift_ids: set[UUID] = set()
    if jasmina_time_shift is not None:
        seeded_shift_ids.add(jasmina_time_shift[0])
    if freja_time_shift is not None:
        seeded_shift_ids.add(freja_time_shift[0])

    extra_past_shifts = [
        item for item in curr_past_shifts if item[2] not in seeded_shift_ids
    ]
    extra_past_days = sorted({item[1] for item in extra_past_shifts})
    early_deviation_day = (
        extra_past_days[0]
        if extra_past_days and extra_past_days[0] < past_open_day
        else None
    )
    mid_deviation_day = (
        extra_past_days[len(extra_past_days) // 2]
        if len(extra_past_days) >= 5
        and extra_past_days[len(extra_past_days) // 2] not in (early_deviation_day, past_open_day)
        else None
    )

    deviation_shift_ids: dict[UUID, tuple[int, str]] = {}
    if early_deviation_day is not None:
        early_day_shifts = [
            item for item in extra_past_shifts if item[1] == early_deviation_day
        ]
        if early_day_shifts:
            chosen_early = early_day_shifts[min(1, len(early_day_shifts) - 1)]
            deviation_shift_ids[chosen_early[2]] = (
                20,
                "Ekstra gaveindpakning og kasseafstemning ved lukketid (+20 min)",
            )
    if mid_deviation_day is not None:
        mid_day_shifts = [
            item for item in extra_past_shifts if item[1] == mid_deviation_day
        ]
        if mid_day_shifts:
            chosen_mid = mid_day_shifts[0]
            deviation_shift_ids[chosen_mid[2]] = (
                15,
                "Mødte 15 min. før aftalt pga. kampagneopsætning",
            )

    for emp_slug, _shift_day, shift_id, s_start, s_end, s_break in extra_past_shifts:
        entry_uuid = _seed_uuid(f"time_entry:curr:{shift_id}")
        audit_uuid = _seed_uuid(f"time_audit:curr:{shift_id}")
        local_in = s_start.astimezone(tz)
        entry_pay_period = f"{local_in.year:04d}-{local_in.month:02d}"

        if shift_id in deviation_shift_ids:
            extra_mins, dev_comment = deviation_shift_ids[shift_id]
            c_in = s_start
            c_out = s_end + timedelta(minutes=extra_mins)
            cur.execute(
                """
                INSERT INTO time_entries (
                    id,
                    employee_id,
                    shift_id,
                    pay_period,
                    clock_in_at,
                    clock_out_at,
                    break_minutes,
                    requested_clock_in_at,
                    requested_clock_out_at,
                    deviation_comment,
                    status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'AFVENTER_GODKENDELSE')
                """,
                (
                    entry_uuid,
                    emp_ids[emp_slug],
                    shift_id,
                    entry_pay_period,
                    c_in,
                    c_out,
                    s_break,
                    c_in,
                    c_out,
                    dev_comment,
                ),
            )
            cur.execute(
                """
                INSERT INTO time_entry_audit_logs (
                    id, time_entry_id, actor_id, action, previous_snapshot, new_snapshot
                )
                VALUES (%s, %s, %s, 'DEVIATION_SUBMITTED', NULL, %s::jsonb)
                """,
                (
                    audit_uuid,
                    entry_uuid,
                    emp_ids[emp_slug],
                    json.dumps(
                        {
                            "status": "AFVENTER_GODKENDELSE",
                            "clock_in_at": c_in.isoformat(),
                            "clock_out_at": c_out.isoformat(),
                            "break_minutes": s_break,
                            "deviation_comment": dev_comment,
                        }
                    ),
                ),
            )
        else:
            c_in = s_start + timedelta(minutes=1)
            c_out = s_end - timedelta(minutes=1)
            cur.execute(
                """
                INSERT INTO time_entries (
                    id,
                    employee_id,
                    shift_id,
                    pay_period,
                    clock_in_at,
                    clock_out_at,
                    break_minutes,
                    status,
                    approval_source,
                    approved_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'GODKENDT', 'AUTO_WITHIN_5M', %s)
                """,
                (
                    entry_uuid,
                    emp_ids[emp_slug],
                    shift_id,
                    entry_pay_period,
                    c_in,
                    c_out,
                    s_break,
                    c_out,
                ),
            )
            cur.execute(
                """
                INSERT INTO time_entry_audit_logs (
                    id, time_entry_id, actor_id, action, previous_snapshot, new_snapshot
                )
                VALUES (%s, %s, %s, 'CLOCK_OUT_AUTO_APPROVED', NULL, %s::jsonb)
                """,
                (
                    audit_uuid,
                    entry_uuid,
                    emp_ids[emp_slug],
                    json.dumps(
                        {
                            "status": "GODKENDT",
                            "approval_source": "AUTO_WITHIN_5M",
                            "clock_in_at": c_in.isoformat(),
                            "clock_out_at": c_out.isoformat(),
                            "break_minutes": s_break,
                        }
                    ),
                ),
            )

    # Sample initial in-app notifications for manager & employee
    cur.execute(
        """
        INSERT INTO notifications (id, recipient_id, category, title_da, body_da, link_path)
        VALUES
            (%s, %s, 'SWAP_AND_SICK', %s, %s, '/vagtbytte'),
            (%s, %s, 'TIME_AND_PAYROLL', %s, %s, '/loenkontrol'),
            (%s, %s, 'CRITICAL_SHIFT', %s, %s, '/min-vagtplan')
        """,
        (
            _seed_uuid("notif:anna:swap"),
            emp_ids["anna"],
            "Vagtbytte afventer din godkendelse",
            "Jasmina har accepteret at overtage Frejas vagt. Godkend eller afvis med ét klik.",
            _seed_uuid("notif:anna:deviation"),
            emp_ids["anna"],
            "Timeafvigelse afventer godkendelse",
            "Freja Lindholm har registreret +30 min ekstra tid pga. travlhed ved lukketid.",
            _seed_uuid("notif:freja:schedule"),
            emp_ids["freja"],
            f"Vagtplan for {curr_label} er udgivet",
            "Se dine vagter og synkronisér med din private kalender under Min vagtplan.",
        ),
    )


def seed_database(
    pool: ConnectionPool[Any],
    *,
    seed_dev_password: str = "",
    store_timezone: str = "Europe/Copenhagen",
    today: date | None = None,
) -> bool:
    """Idempotently seed Frederiksberg Centret reference and demo data.

    - Always ensures minimal singleton store settings, opening hours, shift types, and
      the store group chat thread without overwriting existing values.
    - Seeds default `checklist_templates` ONLY on a fresh initial store creation so
      manager deletions persist across restarts.
    - Seeds operational demo accounts/schedules ONLY when `employees` is empty AND
      `seed_dev_password` is non-empty (cleanly disabled in production when blank).

    Returns:
        `True` if operational demo data was inserted into an empty store, else `False`.
    """

    def _exec() -> bool:
        with pool.connection(timeout=10.0) as conn, conn.transaction(), conn.cursor() as cur:
            shift_type_ids, _is_fresh = _seed_base_configuration(
                cur,
                store_timezone=store_timezone,
            )

            cur.execute("SELECT COUNT(*) AS cnt FROM employees")
            row = cur.fetchone()
            existing_employees = int(row["cnt"]) if row is not None else 0
            if existing_employees > 0:
                return False

            if not seed_dev_password or not seed_dev_password.strip():
                logger.info(
                    "SEED_DEV_PASSWORD is empty; skipping operational demo account seeding."
                )
                return False

            _seed_operational_demo_data(
                cur,
                shift_type_ids=shift_type_ids,
                seed_dev_password=seed_dev_password,
                store_timezone=store_timezone,
                anchor_today=today,
            )
            return True

    return run_db_operation(_exec)
