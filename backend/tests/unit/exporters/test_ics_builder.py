"""Unit tests for the RFC 5545 iCalendar (`.ics`) feed builder (T065, US-07, FR-015).

Verifies:
- RFC 5545 headers (`PRODID:-//BodyShift//The Body Shop//DA`, `METHOD:PUBLISH`,
  `X-WR-CALNAME:BodyShift Vagter`, `CRLF` line endings, `<= 75` UTF-8 octet line folding)
- Embedded `VTIMEZONE` for `Europe/Copenhagen` (`CET` +0100 / `CEST` +0200) and accurate
  local wall-clock `DTSTART`/`DTEND` conversion across winter (CET) and summer (CEST)
- Stable `UID:shift-{shift_id}@bodyshift.local` and incrementing `SEQUENCE:{version}`
- `SUMMARY:{shift_type.name_da} – The Body Shop`
- GDPR-safe `DESCRIPTION` with break minutes and co-worker FIRST NAMES ONLY (zero private
  phone numbers, emails, or wage data)
- 30-day `STATUS:CANCELLED` tombstone retention boundary (retained <= 30d, pruned > 30d,
  deduplicated by highest `SEQUENCE`, and suppressed when shift is currently active).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from bodyshift.business.exporters.ics_builder import (
    CRLF,
    ICAL_CALNAME,
    ICAL_PRODID,
    IcsCancellationTombstone,
    IcsShiftEvent,
    build_ics_calendar,
    build_shift_uid,
    escape_ics_text,
    fold_ics_line,
)

CPH = ZoneInfo("Europe/Copenhagen")


def _unfold_ics(ics_text: str) -> list[str]:
    """Unfold RFC 5545 folded lines (`CRLF + SPACE`) back to logical content lines."""
    assert ics_text.endswith(CRLF)
    unfolded = ics_text.replace(f"{CRLF} ", "")
    return [line for line in unfolded.split(CRLF) if line]


def test_ics_headers_vtimezone_and_cet_cest_timestamps() -> None:
    """Emit valid RFC 5545 headers, embedded Copenhagen VTIMEZONE, and CET/CEST times."""
    winter_shift_id = uuid4()
    summer_shift_id = uuid4()
    now_utc = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)

    # Winter (CET = UTC+1): 09:00 UTC -> 10:00 Copenhagen
    winter_event = IcsShiftEvent(
        shift_id=winter_shift_id,
        shift_type_name_da="Åbnevagt",
        starts_at=datetime(2026, 12, 10, 9, 0, tzinfo=UTC),
        ends_at=datetime(2026, 12, 10, 16, 30, tzinfo=UTC),
        break_minutes=30,
        version=1,
        co_worker_first_names=("Jasmina", "Maja"),
        updated_at=now_utc,
    )
    # Summer (CEST = UTC+2): 08:00 UTC -> 10:00 Copenhagen
    summer_event = IcsShiftEvent(
        shift_id=summer_shift_id,
        shift_type_name_da="Lukkevagt",
        starts_at=datetime(2027, 7, 15, 8, 0, tzinfo=UTC),
        ends_at=datetime(2027, 7, 15, 17, 0, tzinfo=UTC),
        break_minutes=30,
        version=3,
        co_worker_first_names=("Anna",),
        updated_at=now_utc,
    )

    ics = build_ics_calendar([summer_event, winter_event], now_utc=now_utc)

    # Strict CRLF line endings (no bare LF)
    assert "\n" not in ics.replace(CRLF, "")
    # Every raw physical line must be <= 75 UTF-8 octets per RFC 5545 §3.1
    for raw_line in ics.split(CRLF):
        assert len(raw_line.encode("utf-8")) <= 75

    lines = _unfold_ics(ics)
    assert lines[0] == "BEGIN:VCALENDAR"
    assert lines[-1] == "END:VCALENDAR"
    assert "VERSION:2.0" in lines
    assert f"PRODID:{ICAL_PRODID}" in lines
    assert "METHOD:PUBLISH" in lines
    assert f"X-WR-CALNAME:{ICAL_CALNAME}" in lines
    assert "X-WR-TIMEZONE:Europe/Copenhagen" in lines

    # VTIMEZONE block for Europe/Copenhagen (CET/CEST)
    assert "BEGIN:VTIMEZONE" in lines
    assert "TZID:Europe/Copenhagen" in lines
    assert "TZNAME:CEST" in lines
    assert "TZOFFSETTO:+0200" in lines
    assert "TZNAME:CET" in lines
    assert "TZOFFSETTO:+0100" in lines
    assert "END:VTIMEZONE" in lines

    # Stable UIDs, incrementing SEQUENCE, and accurate local wall-clock times
    assert f"UID:{build_shift_uid(winter_shift_id)}" in lines
    assert "SEQUENCE:1" in lines
    assert "DTSTART;TZID=Europe/Copenhagen:20261210T100000" in lines
    assert "DTEND;TZID=Europe/Copenhagen:20261210T173000" in lines
    assert "SUMMARY:Åbnevagt – The Body Shop" in lines

    assert f"UID:{build_shift_uid(summer_shift_id)}" in lines
    assert "SEQUENCE:3" in lines
    assert "DTSTART;TZID=Europe/Copenhagen:20270715T100000" in lines
    assert "DTEND;TZID=Europe/Copenhagen:20270715T190000" in lines
    assert "SUMMARY:Lukkevagt – The Body Shop" in lines

    # Winter event sorts before summer event chronologically
    assert lines.index(f"UID:{build_shift_uid(winter_shift_id)}") < lines.index(
        f"UID:{build_shift_uid(summer_shift_id)}"
    )


def test_ics_sequence_increments_while_uid_stays_stable() -> None:
    """Editing a shift preserves UID while advancing SEQUENCE."""
    shift_id = uuid4()
    start_v1 = datetime(2026, 12, 12, 10, 0, tzinfo=CPH)
    end_v1 = datetime(2026, 12, 12, 16, 30, tzinfo=CPH)
    start_v2 = datetime(2026, 12, 12, 11, 0, tzinfo=CPH)
    end_v2 = datetime(2026, 12, 12, 16, 30, tzinfo=CPH)

    ics_v1 = _unfold_ics(
        build_ics_calendar(
            [
                IcsShiftEvent(
                    shift_id=shift_id,
                    shift_type_name_da="Mellemvagt",
                    starts_at=start_v1,
                    ends_at=end_v1,
                    break_minutes=30,
                    version=1,
                )
            ]
        )
    )
    ics_v2 = _unfold_ics(
        build_ics_calendar(
            [
                IcsShiftEvent(
                    shift_id=shift_id,
                    shift_type_name_da="Mellemvagt",
                    starts_at=start_v2,
                    ends_at=end_v2,
                    break_minutes=0,
                    version=2,
                )
            ]
        )
    )

    uid_line = f"UID:shift-{shift_id}@bodyshift.local"
    assert uid_line in ics_v1
    assert uid_line in ics_v2
    assert "SEQUENCE:1" in ics_v1
    assert "SEQUENCE:2" in ics_v2
    assert "DTSTART;TZID=Europe/Copenhagen:20261212T100000" in ics_v1
    assert "DTSTART;TZID=Europe/Copenhagen:20261212T110000" in ics_v2


def test_ics_description_uses_first_names_only_and_contains_zero_private_data() -> None:
    """GDPR FR-005: DESCRIPTION contains break and co-worker first names only."""
    shift_id = uuid4()
    event = IcsShiftEvent(
        shift_id=shift_id,
        shift_type_name_da="Vareopfyldning",
        starts_at=datetime(2026, 12, 14, 10, 0, tzinfo=CPH),
        ends_at=datetime(2026, 12, 14, 16, 0, tzinfo=CPH),
        break_minutes=30,
        version=1,
        # Even if full names are passed, builder strips down to first names only
        co_worker_first_names=("Anna Jacobsen", "Jasmina Holm"),
    )

    lines = _unfold_ics(build_ics_calendar([event]))
    desc_lines = [line for line in lines if line.startswith("DESCRIPTION:")]
    assert len(desc_lines) == 1
    desc = desc_lines[0]
    assert "Pause: 30 min" in desc
    assert "Anna" in desc
    assert "Jasmina" in desc
    assert "Jacobsen" not in desc
    assert "Holm" not in desc
    assert "@" not in desc
    assert "DKK" not in desc
    assert "tlf" not in desc.lower()
    assert "telefon" not in desc.lower()


def test_ics_tombstone_30_day_retention_deduplication_and_active_override() -> None:
    """STATUS:CANCELLED tombstones retained <=30d, pruned >30d, and deduplicated."""
    now_utc = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    retained_id = uuid4()
    expired_id = uuid4()
    reassigned_back_id = uuid4()

    active_event = IcsShiftEvent(
        shift_id=reassigned_back_id,
        shift_type_name_da="Åbnevagt",
        starts_at=datetime(2027, 1, 5, 10, 0, tzinfo=CPH),
        ends_at=datetime(2027, 1, 5, 17, 0, tzinfo=CPH),
        break_minutes=30,
        version=4,
    )

    tombstones = [
        # Retained: 29 days 23 hours ago (lower sequence duplicate should be dropped)
        IcsCancellationTombstone(
            shift_id=retained_id,
            starts_at=datetime(2026, 12, 5, 10, 0, tzinfo=CPH),
            ends_at=datetime(2026, 12, 5, 16, 0, tzinfo=CPH),
            sequence=2,
            cancelled_at=now_utc - timedelta(days=29, hours=23),
        ),
        IcsCancellationTombstone(
            shift_id=retained_id,
            starts_at=datetime(2026, 12, 5, 10, 0, tzinfo=CPH),
            ends_at=datetime(2026, 12, 5, 16, 0, tzinfo=CPH),
            sequence=5,
            cancelled_at=now_utc - timedelta(days=5),
        ),
        # Expired: 30 days and 1 minute ago -> must be pruned
        IcsCancellationTombstone(
            shift_id=expired_id,
            starts_at=datetime(2026, 11, 20, 10, 0, tzinfo=CPH),
            ends_at=datetime(2026, 11, 20, 16, 0, tzinfo=CPH),
            sequence=2,
            cancelled_at=now_utc - timedelta(days=30, minutes=1),
        ),
        # Reassigned back to same employee: active shift takes precedence over tombstone
        IcsCancellationTombstone(
            shift_id=reassigned_back_id,
            starts_at=datetime(2027, 1, 5, 10, 0, tzinfo=CPH),
            ends_at=datetime(2027, 1, 5, 17, 0, tzinfo=CPH),
            sequence=2,
            cancelled_at=now_utc - timedelta(days=2),
        ),
    ]

    ics = build_ics_calendar([active_event], tombstones, now_utc=now_utc)
    lines = _unfold_ics(ics)

    # Active shift appears once as CONFIRMED (not CANCELLED)
    assert lines.count(f"UID:{build_shift_uid(reassigned_back_id)}") == 1
    # Retained tombstone appears once with highest sequence (5) and STATUS:CANCELLED
    assert lines.count(f"UID:{build_shift_uid(retained_id)}") == 1
    retained_idx = lines.index(f"UID:{build_shift_uid(retained_id)}")
    retained_block = lines[retained_idx : retained_idx + 8]
    assert "SEQUENCE:5" in retained_block
    assert "STATUS:CANCELLED" in retained_block
    # Expired tombstone (> 30 days) is omitted
    assert f"UID:{build_shift_uid(expired_id)}" not in lines


def test_ics_folding_and_escaping_preserve_danish_utf8_characters() -> None:
    """Line folding never splits multibyte UTF-8 Danish glyphs and escapes RFC 5545 punctuation."""
    raw = "DESCRIPTION:" + escape_ics_text(
        "Pause: 30 min\nKolleger på vagt: Søren, Øjvind, Åse; test\\værdi, Ærlighed og Ønsker"
    )
    folded = fold_ics_line(raw)
    for part in folded.split(CRLF):
        encoded = part.encode("utf-8")
        assert len(encoded) <= 75
        # Must round-trip cleanly as valid UTF-8
        assert encoded.decode("utf-8") == part

    restored = folded.replace(f"{CRLF} ", "")
    assert restored == raw
    assert "\\," in raw
    assert "\\;" in raw
    assert "\\\\" in raw
    assert "\\n" in raw
