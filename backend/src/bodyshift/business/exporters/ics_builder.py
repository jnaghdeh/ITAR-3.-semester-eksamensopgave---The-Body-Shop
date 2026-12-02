"""RFC 5545 iCalendar (`.ics`) feed builder for BodyShift (T060, US-07, FR-015).

Layer 2 (business) ONLY: pure Python standard library (`datetime`, `zoneinfo`, `uuid`).
Zero FastAPI, Pydantic, Starlette, or psycopg imports.

Contract (`specs/001-bodyshift-mvp/contracts/realtime-and-external-interfaces.md` §3):
- `PRODID:-//BodyShift//The Body Shop//DA`
- `METHOD:PUBLISH`
- `X-WR-CALNAME:BodyShift Vagter`
- Embedded `VTIMEZONE` for `Europe/Copenhagen` (`CET` +0100 / `CEST` +0200)
- Stable `UID:shift-{shift.id}@bodyshift.local` across edits and swaps
- `SEQUENCE:{shift.version}` incrementing on every edit
- `SUMMARY:{shift_type.name_da} – The Body Shop`
- `DESCRIPTION` containing break duration and overlapping co-worker first names ONLY
  (strictly zero private phone numbers, emails, or wages per GDPR FR-005)
- 30-day `STATUS:CANCELLED` tombstone `VEVENT`s so Apple Calendar and Google Calendar
  automatically remove reassigned, deleted, or swapped-away shifts (`SC-004`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

ICAL_PRODID = "-//BodyShift//The Body Shop//DA"
ICAL_CALNAME = "BodyShift Vagter"
DEFAULT_TIMEZONE = "Europe/Copenhagen"
TOMBSTONE_RETENTION_DAYS = 30
CRLF = "\r\n"
_MAX_OCTETS_PER_LINE = 75


@dataclass(frozen=True, slots=True)
class IcsShiftEvent:
    """Active published shift projected for RFC 5545 VEVENT serialisation."""

    shift_id: UUID
    shift_type_name_da: str
    starts_at: datetime
    ends_at: datetime
    break_minutes: int
    version: int
    co_worker_first_names: tuple[str, ...] = ()
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class IcsCancellationTombstone:
    """Removed/reassigned shift tombstone emitted as `STATUS:CANCELLED` for 30 days."""

    shift_id: UUID
    starts_at: datetime
    ends_at: datetime
    sequence: int
    cancelled_at: datetime


def escape_ics_text(value: str) -> str:
    """Escape text characters per RFC 5545 §3.3.11 (`\\`, `;`, `,`, newlines)."""
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    return (
        normalized.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def fold_ics_line(line: str, max_octets: int = _MAX_OCTETS_PER_LINE) -> str:
    """Fold a single content line at <= 75 UTF-8 octets per RFC 5545 §3.1.

    Never splits a multi-byte UTF-8 character (such as Danish `æ`, `ø`, `å`, `–`).
    Continuation lines start with a single SPACE (`0x20`), which counts toward
    the continuation line's 75-octet budget.
    """
    encoded = line.encode("utf-8")
    if len(encoded) <= max_octets:
        return line

    chunks: list[str] = []
    current: list[str] = []
    current_octets = 0
    budget = max_octets

    for ch in line:
        ch_octets = len(ch.encode("utf-8"))
        if current and current_octets + ch_octets > budget:
            chunks.append("".join(current))
            current = [ch]
            current_octets = ch_octets
            # Continuation lines include a leading space (1 octet)
            budget = max_octets - 1
        else:
            current.append(ch)
            current_octets += ch_octets

    if current:
        chunks.append("".join(current))

    return f"{CRLF} ".join(chunks)


def _format_utc_timestamp(dt: datetime) -> str:
    utc_dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return utc_dt.strftime("%Y%m%dT%H%M%SZ")


def _format_local_timestamp(dt: datetime, tz: ZoneInfo) -> str:
    aware = dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)
    return aware.strftime("%Y%m%dT%H%M%S")


def _build_vtimezone_lines(timezone_name: str) -> list[str]:
    """Emit standard RFC 5545 VTIMEZONE block for `Europe/Copenhagen` (CET/CEST)."""
    return [
        "BEGIN:VTIMEZONE",
        f"TZID:{timezone_name}",
        f"X-LIC-LOCATION:{timezone_name}",
        "BEGIN:DAYLIGHT",
        "TZOFFSETFROM:+0100",
        "TZOFFSETTO:+0200",
        "TZNAME:CEST",
        "DTSTART:19700329T020000",
        "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU",
        "END:DAYLIGHT",
        "BEGIN:STANDARD",
        "TZOFFSETFROM:+0200",
        "TZOFFSETTO:+0100",
        "TZNAME:CET",
        "DTSTART:19701025T030000",
        "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU",
        "END:STANDARD",
        "END:VTIMEZONE",
    ]


def _extract_safe_first_name(raw_name: str) -> str:
    """Return only the first name token for GDPR-safe calendar descriptions."""
    cleaned = raw_name.strip()
    if not cleaned:
        return ""
    return cleaned.split()[0]


def _build_shift_description(event: IcsShiftEvent) -> str:
    lines = [f"Pause: {event.break_minutes} min"]
    first_names = [
        fn
        for name in event.co_worker_first_names
        if (fn := _extract_safe_first_name(name))
    ]
    if first_names:
        lines.append(f"Kolleger på vagt: {', '.join(first_names)}")
    else:
        lines.append("Kolleger på vagt: Ingen overlappende kolleger")
    return "\n".join(lines)


def build_shift_uid(shift_id: UUID) -> str:
    """Return stable RFC 5545 UID for a BodyShift shift."""
    return f"shift-{shift_id}@bodyshift.local"


def build_ics_calendar(
    events: Sequence[IcsShiftEvent],
    tombstones: Sequence[IcsCancellationTombstone] = (),
    *,
    timezone_name: str = DEFAULT_TIMEZONE,
    now_utc: datetime | None = None,
    tombstone_retention_days: int = TOMBSTONE_RETENTION_DAYS,
) -> str:
    """Build a complete RFC 5545 `VCALENDAR` stream with CRLF line endings.

    - Active `events` are emitted as `STATUS:CONFIRMED` `VEVENT`s sorted by `starts_at`.
    - `tombstones` cancelled within `tombstone_retention_days` (default 30 days) for
      shifts NOT currently active in `events` are emitted as `STATUS:CANCELLED`
      `VEVENT`s (deduplicated per `shift_id` keeping the highest `sequence`).
    """
    tz = ZoneInfo(timezone_name)
    reference_now = (
        now_utc.astimezone(UTC)
        if now_utc is not None and now_utc.tzinfo is not None
        else (now_utc.replace(tzinfo=UTC) if now_utc is not None else datetime.now(UTC))
    )
    cutoff_utc = reference_now - timedelta(days=tombstone_retention_days)

    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{ICAL_PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape_ics_text(ICAL_CALNAME)}",
        f"X-WR-TIMEZONE:{timezone_name}",
    ]
    lines.extend(_build_vtimezone_lines(timezone_name))

    active_shift_ids: set[UUID] = set()
    sorted_events = sorted(events, key=lambda e: (e.starts_at, str(e.shift_id)))

    for event in sorted_events:
        active_shift_ids.add(event.shift_id)
        dtstamp = _format_utc_timestamp(event.updated_at or reference_now)
        dtstart = _format_local_timestamp(event.starts_at, tz)
        dtend = _format_local_timestamp(event.ends_at, tz)
        summary = f"{event.shift_type_name_da} – The Body Shop"
        description = _build_shift_description(event)

        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{build_shift_uid(event.shift_id)}",
                f"DTSTAMP:{dtstamp}",
                f"SEQUENCE:{event.version}",
                "STATUS:CONFIRMED",
                f"DTSTART;TZID={timezone_name}:{dtstart}",
                f"DTEND;TZID={timezone_name}:{dtend}",
                f"SUMMARY:{escape_ics_text(summary)}",
                f"DESCRIPTION:{escape_ics_text(description)}",
                "END:VEVENT",
            ]
        )

    # Deduplicate retained tombstones by shift_id (keep highest sequence / latest cancellation)
    # and never emit a CANCELLED VEVENT for a shift currently active in this employee's feed.
    latest_tombstones: dict[UUID, IcsCancellationTombstone] = {}
    for tomb in tombstones:
        if tomb.shift_id in active_shift_ids:
            continue
        cancelled_utc = (
            tomb.cancelled_at.replace(tzinfo=UTC)
            if tomb.cancelled_at.tzinfo is None
            else tomb.cancelled_at.astimezone(UTC)
        )
        if cancelled_utc < cutoff_utc:
            continue
        prev = latest_tombstones.get(tomb.shift_id)
        if prev is None or (tomb.sequence, cancelled_utc) > (
            prev.sequence,
            prev.cancelled_at.replace(tzinfo=UTC)
            if prev.cancelled_at.tzinfo is None
            else prev.cancelled_at.astimezone(UTC),
        ):
            latest_tombstones[tomb.shift_id] = tomb

    sorted_tombstones = sorted(
        latest_tombstones.values(),
        key=lambda t: (t.starts_at, str(t.shift_id)),
    )
    for tomb in sorted_tombstones:
        dtstamp = _format_utc_timestamp(tomb.cancelled_at)
        dtstart = _format_local_timestamp(tomb.starts_at, tz)
        dtend = _format_local_timestamp(tomb.ends_at, tz)

        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{build_shift_uid(tomb.shift_id)}",
                f"DTSTAMP:{dtstamp}",
                f"SEQUENCE:{tomb.sequence}",
                "STATUS:CANCELLED",
                f"DTSTART;TZID={timezone_name}:{dtstart}",
                f"DTEND;TZID={timezone_name}:{dtend}",
                f"SUMMARY:{escape_ics_text('Aflyst vagt – The Body Shop')}",
                "END:VEVENT",
            ]
        )

    lines.append("END:VCALENDAR")
    folded = [fold_ics_line(line) for line in lines]
    return CRLF.join(folded) + CRLF
