"""Reusable 1/2/4-week shift template service (T120, US-08, FR-016).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Enforces:
- `BUTIKSCHEF`-only access (`403 FORBIDDEN_ROLE` for employees)
- Saving 1-, 2-, or 4-week shift templates from an existing schedule (`Europe/Copenhagen`)
- Applying templates strictly into `KLADDE` schedules (`409 SCHEDULE_NOT_DRAFT` otherwise)
- `mode="merge"` (default) alongside existing draft shifts vs. `mode="replace"` replacing
  existing draft shifts in the target date window
- Deactivated template assignees automatically converted to `employee_id=None` unassigned
  shifts with clear Danish `deactivated_assignee_notices_da`
- Immediate 7-rule labour-law, competency, coverage-gap & unavailability compliance evaluation
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from bodyshift.business.exceptions import (
    BodyShiftError,
    ConflictError,
    DatabaseUnavailableError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from bodyshift.business.models import (
    AuthenticatedUser,
    ShiftTemplateApplyResultData,
    ShiftTemplateData,
    ShiftTemplateItemData,
)
from bodyshift.business.services.schedule_service import ScheduleService, _enrich_shift
from bodyshift.data.db import (
    CheckViolationError,
    DataError,
    DataUnavailableError,
    ForeignKeyViolationError,
)
from bodyshift.data.records import ShiftRecord, ShiftTemplateItemRecord, ShiftTemplateRecord
from bodyshift.data.repositories.template_repo import (
    VALID_WEEKS_COUNTS,
    NewShiftTemplateItem,
)
from bodyshift.data.uow import UnitOfWorkFactory

MANAGER_ROLE = "BUTIKSCHEF"
VALID_APPLY_MODES = frozenset({"merge", "replace"})


def _to_template_data(
    record: ShiftTemplateRecord,
    items: list[ShiftTemplateItemRecord],
) -> ShiftTemplateData:
    return ShiftTemplateData(
        id=record.id,
        name=record.name,
        weeks_count=record.weeks_count,
        created_by=record.created_by,
        created_at=record.created_at,
        items=tuple(
            ShiftTemplateItemData(
                id=item.id,
                week_offset=item.week_offset,
                weekday=item.weekday,
                shift_type_id=item.shift_type_id,
                employee_id=item.employee_id,
                start_time=item.start_time,
                end_time=item.end_time,
                break_minutes=item.break_minutes,
            )
            for item in items
        ),
    )


class TemplateService:
    """Use-case service for saving, listing, deleting, and applying shift templates."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        schedule_service: ScheduleService,
        store_timezone: str = "Europe/Copenhagen",
    ) -> None:
        self._uow_factory = uow_factory
        self._schedule_service = schedule_service
        self._tz = ZoneInfo(store_timezone)

    def _require_manager(self, caller: AuthenticatedUser) -> None:
        if caller.role != MANAGER_ROLE:
            raise ForbiddenError()

    def list_templates(self, caller: AuthenticatedUser) -> list[ShiftTemplateData]:
        """List all saved 1/2/4-week shift templates (`BUTIKSCHEF` only)."""
        self._require_manager(caller)
        try:
            with self._uow_factory() as uow:
                rows = uow.templates.list_templates()
                return [_to_template_data(tpl, items) for tpl, items in rows]
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def save_template_from_schedule(
        self,
        caller: AuthenticatedUser,
        *,
        name: str,
        source_schedule_id: UUID,
        weeks_count: int,
    ) -> ShiftTemplateData:
        """Snapshot the first `weeks_count` weeks of `source_schedule_id` into a template."""
        self._require_manager(caller)

        cleaned_name = name.strip()
        if len(cleaned_name) < 2:
            raise ValidationError("Skabelonnavn skal indeholde mindst 2 tegn.")
        if weeks_count not in VALID_WEEKS_COUNTS:
            raise ValidationError("En skabelon skal være på 1, 2 eller 4 uger.")

        try:
            with self._uow_factory() as uow:
                source_schedule = uow.schedules.get_schedule(source_schedule_id)
                if source_schedule is None:
                    raise NotFoundError("Kildevagtplanen blev ikke fundet.")

                source_shifts = uow.schedules.list_shifts_for_schedule(source_schedule_id)
                if not source_shifts:
                    raise ValidationError(
                        "Vagtplanen indeholder ingen vagter, der kan gemmes som skabelon."
                    )

                anchor_monday = source_schedule.start_date - timedelta(
                    days=source_schedule.start_date.weekday()
                )
                new_items: list[NewShiftTemplateItem] = []
                for shift in source_shifts:
                    week_offset = (shift.local_date - anchor_monday).days // 7
                    if not (0 <= week_offset < weeks_count):
                        continue
                    local_start = shift.starts_at.astimezone(self._tz).time().replace(
                        second=0, microsecond=0
                    )
                    local_end = shift.ends_at.astimezone(self._tz).time().replace(
                        second=0, microsecond=0
                    )
                    if local_end <= local_start:
                        continue
                    new_items.append(
                        NewShiftTemplateItem(
                            week_offset=week_offset,
                            weekday=shift.local_date.weekday(),
                            shift_type_id=shift.shift_type_id,
                            employee_id=shift.employee_id,
                            start_time=local_start,
                            end_time=local_end,
                            break_minutes=shift.break_minutes,
                        )
                    )

                if not new_items:
                    raise ValidationError(
                        f"Ingen vagter i de første {weeks_count} uge(r) af vagtplanen "
                        "kunne gemmes i skabelonen."
                    )

                tpl, items = uow.templates.create_template_with_items(
                    name=cleaned_name,
                    weeks_count=weeks_count,
                    created_by=caller.id,
                    items=new_items,
                )
                return _to_template_data(tpl, items)
        except BodyShiftError:
            raise
        except (CheckViolationError, ValueError) as exc:
            raise ValidationError("Ugyldige skabelonoplysninger.") from exc
        except ForeignKeyViolationError as exc:
            raise NotFoundError(
                "En relateret vagttype eller medarbejder blev ikke fundet."
            ) from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def delete_template(self, caller: AuthenticatedUser, template_id: UUID) -> None:
        """Delete a saved shift template (`BUTIKSCHEF` only)."""
        self._require_manager(caller)
        try:
            with self._uow_factory() as uow:
                deleted = uow.templates.delete_template(template_id)
                if not deleted:
                    raise NotFoundError("Vagtskabelonen blev ikke fundet.")
        except BodyShiftError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def apply_template_to_draft(
        self,
        caller: AuthenticatedUser,
        template_id: UUID,
        *,
        target_schedule_id: UUID,
        start_date: date,
        mode: str = "merge",
    ) -> ShiftTemplateApplyResultData:
        """Project a saved template into a `KLADDE` schedule with immediate compliance check."""
        self._require_manager(caller)

        cleaned_mode = mode.strip().lower()
        if cleaned_mode not in VALID_APPLY_MODES:
            raise ValidationError("Tilstand skal være enten 'merge' eller 'replace'.")

        try:
            with self._uow_factory() as uow:
                found = uow.templates.get_template_with_items(template_id)
                if found is None:
                    raise NotFoundError("Vagtskabelonen blev ikke fundet.")
                template, template_items = found

                target_schedule = uow.schedules.get_schedule(target_schedule_id)
                if target_schedule is None:
                    raise NotFoundError("Målvagtplanen blev ikke fundet.")
                if target_schedule.status != "KLADDE":
                    raise ConflictError(
                        "Skabeloner kan kun anvendes på en vagtplan i kladde (KLADDE).",
                        code="SCHEDULE_NOT_DRAFT",
                    )

                target_monday = start_date - timedelta(days=start_date.weekday())
                range_end = target_monday + timedelta(days=template.weeks_count * 7 - 1)
                effective_start = max(start_date, target_schedule.start_date)
                effective_end = min(range_end, target_schedule.end_date)

                if effective_start > effective_end:
                    raise ValidationError(
                        "Startdatoen for skabelonen ligger uden for målvagtplanens datoperiode."
                    )

                if cleaned_mode == "replace":
                    uow.schedules.delete_shifts_in_date_range(
                        target_schedule.id,
                        start_date=effective_start,
                        end_date=effective_end,
                    )

                employees = {
                    emp.id: emp for emp in uow.employees.list_all_with_competencies()
                }
                shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}

                created_records: list[ShiftRecord] = []
                deactivated_notices: list[str] = []

                for item in template_items:
                    target_day = target_monday + timedelta(
                        days=item.week_offset * 7 + item.weekday
                    )
                    if target_day < effective_start or target_day > effective_end:
                        continue

                    assigned_emp_id = item.employee_id
                    if assigned_emp_id is not None:
                        emp = employees.get(assigned_emp_id)
                        if emp is None or not emp.is_active:
                            emp_label = (
                                emp.full_name
                                if emp is not None
                                else "Tidligere medarbejder"
                            )
                            deactivated_notices.append(
                                f"{emp_label} er deaktiveret — vagten "
                                f"{target_day.strftime('%d/%m/%Y')} kl. "
                                f"{item.start_time.strftime('%H:%M')}–"
                                f"{item.end_time.strftime('%H:%M')} blev oprettet som utildelt."
                            )
                            assigned_emp_id = None

                    starts_at_utc = datetime.combine(
                        target_day, item.start_time, tzinfo=self._tz
                    ).astimezone(UTC)
                    ends_at_utc = datetime.combine(
                        target_day, item.end_time, tzinfo=self._tz
                    ).astimezone(UTC)

                    created = uow.schedules.create_shift(
                        schedule_id=target_schedule.id,
                        shift_type_id=item.shift_type_id,
                        employee_id=assigned_emp_id,
                        local_date=target_day,
                        starts_at=starts_at_utc,
                        ends_at=ends_at_utc,
                        break_minutes=item.break_minutes,
                        open_status="NONE",
                        notes=None,
                    )
                    created_records.append(created)

                all_schedule_shifts = uow.schedules.list_shifts_for_schedule(target_schedule.id)
                warnings, coverage_gaps = self._schedule_service.evaluate_draft_in_uow(
                    uow,
                    schedule=target_schedule,
                    shifts=all_schedule_shifts,
                    shift_types=shift_types,
                    employees=employees,
                )

                enriched_created = tuple(
                    _enrich_shift(
                        rec,
                        shift_types_by_id=shift_types,
                        employees_by_id=employees,
                        all_shifts=all_schedule_shifts,
                        pending_confirmations_by_shift={},
                    )
                    for rec in created_records
                )

                return ShiftTemplateApplyResultData(
                    created_shifts=enriched_created,
                    warnings=tuple(warnings),
                    coverage_gaps=tuple(coverage_gaps),
                    deactivated_assignee_notices_da=tuple(deactivated_notices),
                )
        except BodyShiftError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc
