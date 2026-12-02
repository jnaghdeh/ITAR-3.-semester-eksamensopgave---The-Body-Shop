"""Payroll export service for `salary.dk` UTF-8 BOM CSV generation & locking (T113, US-19).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Enforces `FR-032`:
- `BUTIKSCHEF` only (`403 FORBIDDEN_ROLE` for non-managers)
- Returns frozen immutable `payroll_exports.csv_content` snapshot if `pay_period` was already
  exported (guarantees idempotent re-downloads and locks the period permanently)
- Hard-blocks with `409 PAYROLL_EXPORT_BLOCKED` listing every open clock-in or unapproved
  (`REGISTRERET`, `AFVENTER_GODKENDELSE`, `AFVIST_RETUR`) entry in `pay_period`
- Generates UTF-8 BOM `;`-delimited Danish CSV via `salary_csv.py`, persists immutable
  `payroll_exports` audit record (`pay_period UNIQUE`, `employee_count`, `total_gross_dkk`,
  `csv_content`, `csv_sha256`, `exported_by`), and returns downloadable CSV bytes
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from bodyshift.business.exceptions import (
    BodyShiftError,
    ConflictError,
    DatabaseUnavailableError,
    ForbiddenError,
    ValidationError,
)
from bodyshift.business.exporters.salary_csv import (
    UTF8_BOM_BYTES,
    PayrollEntryInterval,
    SalaryCsvEmployeeInput,
    build_salary_csv,
)
from bodyshift.business.models import AuthenticatedUser, PayrollExportData
from bodyshift.data.db import DataError, DataUnavailableError, UniqueViolationError
from bodyshift.data.records import PayrollExportRecord, TimeEntryRecord
from bodyshift.data.repositories.time_entry_repo import PAY_PERIOD_PATTERN
from bodyshift.data.uow import UnitOfWorkFactory

MANAGER_ROLE = "BUTIKSCHEF"
DEFAULT_EVENING_SUPPLEMENT_DKK = Decimal("29.00")
DEFAULT_SATURDAY_SUPPLEMENT_DKK = Decimal("52.00")
DEFAULT_SUNDAY_HOLIDAY_SUPPLEMENT_DKK = Decimal("58.00")


def _validate_pay_period(pay_period: str) -> str:
    cleaned = pay_period.strip()
    if not PAY_PERIOD_PATTERN.match(cleaned):
        raise ValidationError(
            "Ugyldig lønperiode. Brug formatet ÅÅÅÅ-MM, f.eks. 2026-12."
        )
    return cleaned


def _blocking_reason_da(record: TimeEntryRecord) -> str:
    if record.clock_out_at is None:
        return "Åben indstempling mangler udstempling."
    if record.status == "AFVENTER_GODKENDELSE":
        return "Tidsafvigelse afventer butikschefens godkendelse."
    if record.status == "AFVIST_RETUR":
        return "Returneret registrering afventer medarbejderens rettelse."
    return "Tidsregistrering er endnu ikke godkendt."


def _ensure_bom_bytes(csv_content: str) -> bytes:
    raw = csv_content.encode("utf-8")
    if not raw.startswith(UTF8_BOM_BYTES):
        return UTF8_BOM_BYTES + raw
    return raw


def _record_to_export_data(
    record: PayrollExportRecord,
    *,
    was_already_exported: bool,
) -> PayrollExportData:
    return PayrollExportData(
        pay_period=record.pay_period,
        filename=f"bodyshift-loengrundlag-{record.pay_period}.csv",
        csv_bytes=_ensure_bom_bytes(record.csv_content),
        csv_sha256=record.csv_sha256,
        employee_count=record.employee_count,
        total_gross_dkk=record.total_gross_dkk,
        exported_at=record.exported_at,
        was_already_exported=was_already_exported,
    )


class PayrollService:
    """Orchestrates pre-export gating, `salary.dk` CSV generation, and immutable snapshots."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        store_timezone: str = "Europe/Copenhagen",
    ) -> None:
        self._uow_factory = uow_factory
        self._store_timezone = store_timezone
        self._tz = ZoneInfo(store_timezone)

    def export_period_csv(
        self,
        manager: AuthenticatedUser,
        pay_period: str,
    ) -> PayrollExportData:
        """Export or re-download the frozen `salary.dk` CSV snapshot for `pay_period`."""
        if manager.role != MANAGER_ROLE:
            raise ForbiddenError()

        period = _validate_pay_period(pay_period)

        try:
            with self._uow_factory() as uow:
                existing = uow.time_entries.get_payroll_export(period)
                if existing is not None:
                    return _record_to_export_data(existing, was_already_exported=True)

                employees = uow.employees.list_all_with_competencies()
                employees_by_id = {emp.id: emp for emp in employees}

                blocking = uow.time_entries.list_blocking_entries_for_period(period)
                if blocking:
                    blocking_payload: list[dict[str, Any]] = []
                    for rec in blocking:
                        emp = employees_by_id.get(rec.employee_id)
                        emp_name = emp.full_name if emp is not None else "Ukendt medarbejder"
                        local_day = rec.clock_in_at.astimezone(self._tz).date()
                        blocking_payload.append(
                            {
                                "entry_id": str(rec.id),
                                "employee_id": str(rec.employee_id),
                                "employee_name": emp_name,
                                "local_date": local_day.isoformat(),
                                "clock_in_at": rec.clock_in_at.astimezone(UTC).isoformat(),
                                "status": rec.status,
                                "reason_da": _blocking_reason_da(rec),
                            }
                        )
                    count = len(blocking_payload)
                    noun = "tidsregistrering" if count == 1 else "tidsregistreringer"
                    raise ConflictError(
                        detail=(
                            f"Løneksport for {period} er blokeret: {count} uafklaret(e) "
                            f"{noun} skal godkendes, før eksporten kan gennemføres."
                        ),
                        code="PAYROLL_EXPORT_BLOCKED",
                        extra={"blocking_entries": blocking_payload},
                    )

                settings_row = uow.store_settings.get_settings()
                evening_rate = (
                    settings_row.supplement_evening_dkk
                    if settings_row is not None
                    else DEFAULT_EVENING_SUPPLEMENT_DKK
                )
                saturday_rate = (
                    settings_row.supplement_saturday_dkk
                    if settings_row is not None
                    else DEFAULT_SATURDAY_SUPPLEMENT_DKK
                )
                sunday_holiday_rate = (
                    settings_row.supplement_sunday_holiday_dkk
                    if settings_row is not None
                    else DEFAULT_SUNDAY_HOLIDAY_SUPPLEMENT_DKK
                )
                effective_tz = (
                    settings_row.timezone
                    if settings_row is not None and settings_row.timezone
                    else self._store_timezone
                )

                entries = uow.time_entries.list_by_period(period)
                intervals_by_emp: dict[UUID, list[PayrollEntryInterval]] = defaultdict(list)
                for rec in entries:
                    if rec.status != "GODKENDT" or rec.clock_out_at is None:
                        continue
                    intervals_by_emp[rec.employee_id].append(
                        PayrollEntryInterval(
                            clock_in_at=rec.clock_in_at,
                            clock_out_at=rec.clock_out_at,
                            break_minutes=rec.break_minutes,
                        )
                    )

                csv_inputs: list[SalaryCsvEmployeeInput] = []
                for emp_id, emp_intervals in intervals_by_emp.items():
                    emp = employees_by_id.get(emp_id)
                    if emp is None:
                        continue
                    csv_inputs.append(
                        SalaryCsvEmployeeInput(
                            employee_id=emp.id,
                            full_name=emp.full_name,
                            email=emp.email,
                            hourly_wage_dkk=emp.hourly_wage_dkk,
                            entries=tuple(emp_intervals),
                        )
                    )

                csv_result = build_salary_csv(
                    period,
                    csv_inputs,
                    supplement_evening_dkk=evening_rate,
                    supplement_saturday_dkk=saturday_rate,
                    supplement_sunday_holiday_dkk=sunday_holiday_rate,
                    store_timezone=effective_tz,
                )

                persisted = uow.time_entries.insert_payroll_export(
                    pay_period=period,
                    exported_by=manager.id,
                    employee_count=csv_result.employee_count,
                    total_gross_dkk=csv_result.total_gross_dkk,
                    csv_content=csv_result.csv_content,
                    csv_sha256=csv_result.csv_sha256,
                )
                return _record_to_export_data(persisted, was_already_exported=False)
        except BodyShiftError:
            raise
        except UniqueViolationError:
            # Concurrent export race: return the winning frozen snapshot idempotently
            with self._uow_factory() as uow:
                existing = uow.time_entries.get_payroll_export(period)
                if existing is not None:
                    return _record_to_export_data(existing, was_already_exported=True)
            raise ConflictError(
                "Lønperioden blev samtidig eksporteret af en anden session. Prøv igen.",
                code="PAYROLL_EXPORT_CONFLICT",
            ) from None
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc
