"""Acute sickness reporting, manager review & 1-click shift release (T079, T083, US-12, US-13).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Enforces:
- Acute sick-report submission on one or more upcoming/in-progress published shifts
  (before `ends_at`; past/ended shifts rejected with `409 Conflict`).
- Employee submissions start in `AFVENTER_CHEF` (shift NOT yet flagged
  `is_sick_reported=True`) and immediately notify all active `BUTIKSCHEF` users
  with an urgent `SWAP_AND_SICK` alert.
- Direct *Butikschef* registrations immediately enter `GODKENDT`, flag
  `shifts.is_sick_reported=True`, re-evaluate FR-010/FR-011 staffing gaps,
  keyholder coverage, and solo-*Nyansat* supervision, and emit `shift.updated`.
- Manager review (`GODKEND` / `AFVIS`) with a strict 15-minute reversal grace
  window (blocked with `409 Conflict` once expired or if the shift has already
  been claimed/reassigned to a colleague).
- 1-click release (`release_sick_shift`, FR-023): verifies `GODKENDT` status,
  sets `shifts.open_status='LEDIG_GRUNDET_SYGDOM'`, records `released_as_open_at`
  and `released_by`, filters candidates via `swap_service.get_eligible_colleagues`
  (all 7 compliance & competency rules), dispatches urgent `SWAP_AND_SICK` alerts
  exclusively to eligible colleagues, and broadcasts `shift.updated` over WebSocket.
- Strict GDPR health-note privacy: `sick_reports.note` is ONLY visible to the
  reporting employee and `BUTIKSCHEF`, and never broadcast over WebSockets or
  projected to unrelated colleagues.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any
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
    ColleagueSummary,
    ComplianceWarningData,
    CoverageGap,
    NotificationInput,
    NotificationItem,
    ShiftDetail,
    SickReportItem,
    SickShiftReleaseResult,
    StoreOpeningHour,
)
from bodyshift.business.rules.competencies import (
    check_day_keyholder_coverage,
    check_nyansat_supervision_for_date,
)
from bodyshift.business.rules.engine import (
    RuleEmployeeInput,
    RuleShiftInput,
    ShiftCoverageInput,
    evaluate_coverage_gaps,
)
from bodyshift.business.services.notification_service import NotificationService
from bodyshift.data.db import DataError, DataUnavailableError
from bodyshift.data.records import (
    EmployeeRecord,
    ShiftRecord,
    ShiftTypeRecord,
    SickReportRecord,
    StoreOpeningHourRecord,
)
from bodyshift.data.uow import UnitOfWork, UnitOfWorkFactory

if TYPE_CHECKING:
    from bodyshift.business.services.swap_service import SwapService

REVERSAL_GRACE_WINDOW = timedelta(minutes=15)
VALID_REVIEW_DECISIONS = frozenset({"GODKEND", "AFVIS"})


def _to_opening_hour(record: StoreOpeningHourRecord) -> StoreOpeningHour:
    return StoreOpeningHour(
        weekday=record.weekday,
        is_open=record.is_open,
        opens_at=record.opens_at,
        closes_at=record.closes_at,
        closed_on_public_holidays=record.closed_on_public_holidays,
    )


def _to_rule_employee(record: EmployeeRecord) -> RuleEmployeeInput:
    return RuleEmployeeInput(
        id=record.id,
        full_name=record.full_name,
        competencies=record.competencies,
        contract_weekly_hours=record.contract_weekly_hours,
        is_active=record.is_active,
    )


def _to_rule_shift(
    record: ShiftRecord,
    shift_types_by_id: Mapping[UUID, ShiftTypeRecord],
) -> RuleShiftInput:
    st = shift_types_by_id.get(record.shift_type_id)
    return RuleShiftInput(
        id=record.id,
        employee_id=record.employee_id,
        starts_at=record.starts_at,
        ends_at=record.ends_at,
        break_minutes=record.break_minutes,
        shift_type_code=st.code if st is not None else "AABNEVAGT",
        local_date=record.local_date,
        is_sick_reported=record.is_sick_reported,
        open_status=record.open_status,
    )


def _to_sick_report_item(
    record: SickReportRecord,
    *,
    viewer: AuthenticatedUser,
    eligible_colleagues_notified: int | None = None,
) -> SickReportItem:
    """Project `SickReportRecord` enforcing GDPR privacy on `note`."""
    can_view_note = (
        viewer.role == "BUTIKSCHEF" or viewer.id == record.employee_id
    )
    return SickReportItem(
        id=record.id,
        shift_id=record.shift_id,
        employee_id=record.employee_id,
        employee_name=record.employee_name,
        status=record.status,
        note=record.note if can_view_note else None,
        reviewed_by=record.reviewed_by,
        reviewed_at=record.reviewed_at,
        released_as_open_at=record.released_as_open_at,
        released_by=record.released_by,
        reported_at=record.reported_at,
        eligible_colleagues_notified=eligible_colleagues_notified,
    )


def _to_colleague_summary(record: EmployeeRecord) -> ColleagueSummary:
    return ColleagueSummary(
        id=record.id,
        full_name=record.full_name,
        role=record.role,
        competencies=record.competencies,
        is_active=record.is_active,
    )


def _enrich_shift(
    shift: ShiftRecord,
    *,
    shift_types_by_id: Mapping[UUID, ShiftTypeRecord],
    employees_by_id: Mapping[UUID, EmployeeRecord],
    day_shifts: Sequence[ShiftRecord],
    pending_confirmation_id: UUID | None = None,
) -> ShiftDetail:
    st = shift_types_by_id[shift.shift_type_id]
    emp_rec = (
        employees_by_id.get(shift.employee_id)
        if shift.employee_id is not None
        else None
    )
    employee_summary = (
        _to_colleague_summary(emp_rec) if emp_rec is not None else None
    )

    co_workers: list[ColleagueSummary] = []
    seen_ids: set[UUID] = set()
    for other in day_shifts:
        if other.id == shift.id or other.employee_id is None or other.is_sick_reported:
            continue
        if other.employee_id == shift.employee_id or other.employee_id in seen_ids:
            continue
        if other.starts_at < shift.ends_at and other.ends_at > shift.starts_at:
            other_emp = employees_by_id.get(other.employee_id)
            if other_emp is not None:
                seen_ids.add(other.employee_id)
                co_workers.append(_to_colleague_summary(other_emp))

    return ShiftDetail(
        id=shift.id,
        schedule_id=shift.schedule_id,
        shift_type_id=shift.shift_type_id,
        shift_type_code=st.code,
        shift_type_name_da=st.name_da,
        color_hex=st.color_hex,
        employee=employee_summary,
        local_date=shift.local_date,
        starts_at=shift.starts_at,
        ends_at=shift.ends_at,
        break_minutes=shift.break_minutes,
        open_status=shift.open_status,
        is_sick_reported=shift.is_sick_reported,
        notes=shift.notes,
        co_workers=tuple(co_workers),
        warnings=(),
        pending_confirmation_id=pending_confirmation_id,
        version=shift.version,
    )


class SickLeaveService:
    """Business logic for acute sickness reporting, approval & 1-click release (US-12, US-13)."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        notification_service: NotificationService | None = None,
        swap_service: SwapService | None = None,
        store_timezone: str = "Europe/Copenhagen",
    ) -> None:
        self._uow_factory = uow_factory
        self._notification_service = notification_service
        self._swap_service = swap_service
        self._store_timezone = store_timezone
        self._tz = ZoneInfo(store_timezone)

    def _fmt_date_da(self, local_date: date) -> str:
        return local_date.strftime("%d.%m.%Y")

    def _fmt_time_range_da(self, starts_at: datetime, ends_at: datetime) -> str:
        s = starts_at.astimezone(self._tz).strftime("%H:%M")
        e = ends_at.astimezone(self._tz).strftime("%H:%M")
        return f"{s}–{e}"

    def _persist_notifications(
        self,
        uow: UnitOfWork,
        items: Sequence[NotificationInput],
    ) -> list[NotificationItem]:
        if not items or self._notification_service is None:
            return []
        return self._notification_service.persist_in_uow(uow, items)

    def _dispatch_notifications(
        self,
        items: Sequence[NotificationItem],
    ) -> None:
        if items and self._notification_service is not None:
            self._notification_service.dispatch_notifications(items)

    def _emit_realtime_event(
        self,
        event: str,
        recipient_ids: Sequence[UUID] | None,
        data: dict[str, Any],
    ) -> None:
        if self._notification_service is not None:
            self._notification_service.emit_realtime_event(event, recipient_ids, data)

    def _find_eligible_colleagues_for_sick_shift(
        self,
        actor: AuthenticatedUser,
        shift_id: UUID,
    ) -> list[UUID]:
        """Evaluate 7-rule compliance + competency eligibility for a released sick shift."""
        if self._swap_service is None:
            return []
        eligible_candidates = self._swap_service.get_eligible_colleagues(
            actor,
            shift_id,
        )
        return [
            cand.employee.id
            for cand in eligible_candidates
            if cand.is_eligible and cand.employee.id != actor.id
        ]

    def _dispatch_sick_release_notifications(
        self,
        actor: AuthenticatedUser,
        *,
        shift_id: UUID,
        shift_type_name_da: str,
        local_date: date,
        starts_at: datetime,
        ends_at: datetime,
    ) -> list[UUID]:
        """Evaluate eligible colleagues and dispatch urgent `SWAP_AND_SICK` notifications (T162)."""
        notified_ids = self._find_eligible_colleagues_for_sick_shift(actor, shift_id)
        if notified_ids and self._notification_service is not None:
            date_str = self._fmt_date_da(local_date)
            time_str = self._fmt_time_range_da(starts_at, ends_at)
            notif_inputs = [
                NotificationInput(
                    recipient_id=emp_id,
                    category="SWAP_AND_SICK",
                    title_da=f"Akut ledig vagt grundet sygdom ({date_str})",
                    body_da=(
                        f"{shift_type_name_da} d. {date_str} ({time_str}) "
                        f"er frigivet som Ledig grundet Sygdom. Du opfylder alle krav og "
                        f"kan overtage vagten direkte under Ledige vagter."
                    ),
                    link_path="/vagtbytte",
                )
                for emp_id in notified_ids
            ]
            self._notification_service.create_and_dispatch(notif_inputs)
        return notified_ids

    def _evaluate_day_coverage_impact(
        self,
        uow: UnitOfWork,
        *,
        local_date: date,
        employees_by_id: Mapping[UUID, EmployeeRecord],
        shift_types_by_id: Mapping[UUID, ShiftTypeRecord],
        opening_hours: Sequence[StoreOpeningHour],
    ) -> tuple[list[CoverageGap], list[ComplianceWarningData]]:
        """Re-evaluate FR-010 gaps and FR-011 keyholder/solo-Nyansat rules on `local_date`."""
        win_start = datetime.combine(
            local_date - timedelta(days=1), time.min, tzinfo=self._tz
        ).astimezone(UTC)
        win_end = datetime.combine(
            local_date + timedelta(days=2), time.min, tzinfo=self._tz
        ).astimezone(UTC)

        published_shifts = uow.schedules.list_shifts_in_window(
            win_start,
            win_end,
            schedule_status="UDGIVET",
        )
        day_shifts = [s for s in published_shifts if s.local_date == local_date]

        coverage_inputs = [
            ShiftCoverageInput(
                local_date=s.local_date,
                starts_at=s.starts_at,
                ends_at=s.ends_at,
                employee_id=s.employee_id,
                is_sick_reported=s.is_sick_reported,
                open_status=s.open_status,
            )
            for s in day_shifts
        ]
        employee_competencies = {
            emp_id: emp.competencies for emp_id, emp in employees_by_id.items()
        }
        gaps = evaluate_coverage_gaps(
            start_date=local_date,
            end_date=local_date,
            shifts=coverage_inputs,
            employee_competencies=employee_competencies,
            opening_hours=opening_hours,
            store_timezone=self._store_timezone,
        )

        rule_employees = {
            emp_id: _to_rule_employee(emp) for emp_id, emp in employees_by_id.items()
        }
        rule_shifts = [_to_rule_shift(s, shift_types_by_id) for s in day_shifts]
        warnings: list[ComplianceWarningData] = []
        warnings.extend(
            check_day_keyholder_coverage(
                local_date=local_date,
                shifts=rule_shifts,
                employees=rule_employees,
                opening_hours=opening_hours,
                day_severity="BLOCKING",
                store_timezone=self._store_timezone,
            )
        )
        warnings.extend(
            check_nyansat_supervision_for_date(
                local_date=local_date,
                shifts=rule_shifts,
                employees=rule_employees,
                store_timezone=self._store_timezone,
            )
        )
        return gaps, warnings

    def list_sick_reports(self, actor: AuthenticatedUser) -> list[SickReportItem]:
        """List sick reports scoped by role (own reports for employee; all for Butikschef)."""
        try:
            with self._uow_factory() as uow:
                if actor.role == "BUTIKSCHEF":
                    rows = uow.sick_reports.list_all_store()
                else:
                    rows = uow.sick_reports.list_for_employee(actor.id)
                return [_to_sick_report_item(row, viewer=actor) for row in rows]
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def report_acute_sickness(
        self,
        actor: AuthenticatedUser,
        *,
        shift_ids: Sequence[UUID],
        employee_id: UUID | None = None,
        note: str | None = None,
    ) -> list[SickReportItem]:
        """Submit acute sick report for one or more upcoming/in-progress published shifts.

        - `BUTIKSMEDARBEJDER`: forced to own shifts (`403` on another employee's shift),
          created in `AFVENTER_CHEF` (shift NOT yet marked sick), sending urgent
          `SWAP_AND_SICK` notifications to all active `BUTIKSCHEF` accounts.
        - `BUTIKSCHEF`: direct registration immediately marked `GODKENDT`, setting
          `shifts.is_sick_reported=True`, re-evaluating FR-010/FR-011 coverage, and
          emitting `shift.updated` over WebSocket.
        """
        # Preserve input order while removing duplicate shift IDs
        unique_shift_ids: list[UUID] = list(dict.fromkeys(shift_ids))
        if not unique_shift_ids:
            raise ValidationError("Vælg mindst én vagt til sygemelding.")

        cleaned_note = note.strip() if note and note.strip() else None
        is_manager = actor.role == "BUTIKSCHEF"
        now_utc = datetime.now(UTC)

        committed_notifications: list[NotificationItem] = []
        ws_shift_events: list[dict[str, Any]] = []
        created_items: list[SickReportItem] = []
        auto_release_targets: list[tuple[SickReportRecord, ShiftRecord, str, dict[str, Any]]] = []

        try:
            with self._uow_factory() as uow:
                employees_list = uow.employees.list_all_with_competencies()
                employees_by_id = {emp.id: emp for emp in employees_list}
                active_managers = [
                    emp
                    for emp in employees_list
                    if emp.is_active and emp.role == "BUTIKSCHEF"
                ]
                shift_types_by_id = {
                    st.id: st for st in uow.store_settings.list_shift_types()
                }
                opening_hours = [
                    _to_opening_hour(oh)
                    for oh in uow.store_settings.get_opening_hours()
                ]

                if is_manager and employee_id is not None and employee_id not in employees_by_id:
                    raise NotFoundError("Medarbejderen blev ikke fundet.")

                # Lock shifts in deterministic UUID order to prevent deadlocks
                locked_shifts: dict[UUID, ShiftRecord] = {}
                for sid in sorted(unique_shift_ids):
                    shift = uow.schedules.get_shift(sid, for_update=True)
                    if shift is None:
                        raise NotFoundError("Vagten blev ikke fundet.")
                    locked_shifts[sid] = shift

                # Validate every requested shift before mutating any row
                validated_targets: list[tuple[ShiftRecord, UUID]] = []
                for sid in unique_shift_ids:
                    shift = locked_shifts[sid]
                    schedule = uow.schedules.get_schedule(shift.schedule_id)
                    if schedule is None or schedule.status != "UDGIVET":
                        raise ConflictError(
                            "Du kan kun melde akut sygdom på udgivne vagter.",
                            code="SHIFT_NOT_PUBLISHED",
                        )

                    if shift.ends_at <= now_utc:
                        raise ConflictError(
                            "Vagten er allerede afsluttet og kan ikke sygemeldes.",
                            code="SHIFT_ALREADY_ENDED",
                        )

                    if shift.employee_id is None:
                        raise ConflictError(
                            "En utildelt vagt kan ikke sygemeldes.",
                            code="SHIFT_UNASSIGNED",
                        )

                    if not is_manager:
                        if shift.employee_id != actor.id:
                            raise ForbiddenError(
                                "Du kan kun melde sygdom på dine egne vagter.",
                                code="FORBIDDEN_OWNERSHIP",
                            )
                        target_emp_id = actor.id
                    else:
                        if employee_id is not None and shift.employee_id != employee_id:
                            raise ConflictError(
                                "Den valgte vagt tilhører ikke den angivne medarbejder.",
                                code="SHIFT_EMPLOYEE_MISMATCH",
                            )
                        target_emp_id = shift.employee_id

                    existing_active = uow.sick_reports.get_active_for_shift(shift.id)
                    if existing_active is not None or shift.is_sick_reported:
                        raise ConflictError(
                            "Der findes allerede en aktiv sygemelding på denne vagt.",
                            code="SICK_REPORT_ALREADY_EXISTS",
                        )

                    validated_targets.append((shift, target_emp_id))

                pending_notifs: list[NotificationInput] = []
                created_records: list[tuple[SickReportRecord, ShiftRecord]] = []

                for shift, target_emp_id in validated_targets:
                    if is_manager:
                        report = uow.sick_reports.create_sick_report(
                            shift_id=shift.id,
                            employee_id=target_emp_id,
                            note=cleaned_note,
                            status="GODKENDT",
                            reviewed_by=actor.id,
                            reviewed_at=now_utc,
                        )
                        released_report = uow.sick_reports.mark_released(
                            report.id,
                            released_by=actor.id,
                            released_as_open_at=now_utc,
                        )
                        assert released_report is not None
                        updated_shift = uow.schedules.update_shift(
                            shift.id,
                            is_sick_reported=True,
                            open_status="LEDIG_GRUNDET_SYGDOM",
                            increment_version=True,
                        )
                        assert updated_shift is not None
                        created_records.append((released_report, updated_shift))
                    else:
                        report = uow.sick_reports.create_sick_report(
                            shift_id=shift.id,
                            employee_id=target_emp_id,
                            note=cleaned_note,
                            status="AFVENTER_CHEF",
                            reviewed_by=None,
                            reviewed_at=None,
                        )
                        created_records.append((report, shift))

                if is_manager:
                    # Re-evaluate FR-010/FR-011 coverage on every affected local date
                    impacted_dates = sorted(
                        {s.local_date for _, s in created_records}
                    )
                    impact_by_date: dict[
                        date, tuple[list[CoverageGap], list[ComplianceWarningData]]
                    ] = {}
                    for day in impacted_dates:
                        impact_by_date[day] = self._evaluate_day_coverage_impact(
                            uow,
                            local_date=day,
                            employees_by_id=employees_by_id,
                            shift_types_by_id=shift_types_by_id,
                            opening_hours=opening_hours,
                        )

                    for report, updated_shift in created_records:
                        date_str = self._fmt_date_da(updated_shift.local_date)
                        time_str = self._fmt_time_range_da(
                            updated_shift.starts_at, updated_shift.ends_at
                        )
                        st = shift_types_by_id.get(updated_shift.shift_type_id)
                        st_name = st.name_da if st is not None else "Vagt"
                        if report.employee_id != actor.id:
                            pending_notifs.append(
                                NotificationInput(
                                    recipient_id=report.employee_id,
                                    category="SWAP_AND_SICK",
                                    title_da="Sygemelding registreret",
                                    body_da=(
                                        f"Butikschefen har registreret dig sygemeldt "
                                        f"på vagten d. {date_str} ({time_str})."
                                    ),
                                    link_path="/utilgaengelighed",
                                )
                            )
                        gaps, warnings = impact_by_date[updated_shift.local_date]
                        ws_payload = {
                            "shift_id": str(updated_shift.id),
                            "schedule_id": str(updated_shift.schedule_id),
                            "local_date": updated_shift.local_date.isoformat(),
                            "is_sick_reported": updated_shift.is_sick_reported,
                            "open_status": updated_shift.open_status,
                            "sick_report_id": str(report.id),
                            "sick_report_status": report.status,
                            "released_as_open_at": (
                                report.released_as_open_at.isoformat()
                                if report.released_as_open_at is not None
                                else None
                            ),
                            "coverage_gap_count": len(gaps),
                            "compliance_warning_count": len(warnings),
                        }
                        auto_release_targets.append((report, updated_shift, st_name, ws_payload))
                else:
                    # Employee submission: urgent SWAP_AND_SICK alert to all active managers
                    shift_labels = ", ".join(
                        f"{self._fmt_date_da(s.local_date)} "
                        f"({self._fmt_time_range_da(s.starts_at, s.ends_at)})"
                        for _, s in created_records
                    )
                    count = len(created_records)
                    vagt_word = "vagt" if count == 1 else "vagter"
                    for manager in active_managers:
                        pending_notifs.append(
                            NotificationInput(
                                recipient_id=manager.id,
                                category="SWAP_AND_SICK",
                                title_da="Akut sygemelding – afventer godkendelse",
                                body_da=(
                                    f"{actor.full_name} har meldt akut sygdom på "
                                    f"{count} {vagt_word} ({shift_labels}). "
                                    f"Godkend eller afvis sygemeldingen i appen."
                                ),
                                link_path="/utilgaengelighed",
                            )
                        )

                committed_notifications = self._persist_notifications(
                    uow, pending_notifs
                )
                if not is_manager:
                    created_items = [
                        _to_sick_report_item(report, viewer=actor)
                        for report, _ in created_records
                    ]
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        self._dispatch_notifications(committed_notifications)
        if auto_release_targets:
            for report, updated_shift, st_name, ws_payload in auto_release_targets:
                notified_ids = self._dispatch_sick_release_notifications(
                    actor,
                    shift_id=updated_shift.id,
                    shift_type_name_da=st_name,
                    local_date=updated_shift.local_date,
                    starts_at=updated_shift.starts_at,
                    ends_at=updated_shift.ends_at,
                )
                ws_payload["notified_employee_ids"] = [str(uid) for uid in notified_ids]
                ws_shift_events.append(ws_payload)
                created_items.append(
                    _to_sick_report_item(
                        report,
                        viewer=actor,
                        eligible_colleagues_notified=len(notified_ids),
                    )
                )
        for payload in ws_shift_events:
            self._emit_realtime_event("shift.updated", None, payload)

        return created_items

    def review_sick_report(
        self,
        actor: AuthenticatedUser,
        sick_report_id: UUID,
        *,
        decision: str,
    ) -> SickReportItem:
        """Approve or reject an employee sick report (`BUTIKSCHEF` only, 15-min grace window)."""
        if actor.role != "BUTIKSCHEF":
            raise ForbiddenError()
        if decision not in VALID_REVIEW_DECISIONS:
            raise ValidationError("Ugyldig beslutning. Brug GODKEND eller AFVIS.")

        target_status = "GODKENDT" if decision == "GODKEND" else "AFVIST"
        now_utc = datetime.now(UTC)

        committed_notifications: list[NotificationItem] = []
        ws_payload: dict[str, Any] | None = None
        auto_release_meta: tuple[SickReportRecord, ShiftRecord, str] | None = None

        try:
            with self._uow_factory() as uow:
                report = uow.sick_reports.get_by_id(sick_report_id, for_update=True)
                if report is None:
                    raise NotFoundError("Sygemeldingen blev ikke fundet.")

                shift = uow.schedules.get_shift(report.shift_id, for_update=True)
                if shift is None:
                    raise NotFoundError("Den tilknyttede vagt blev ikke fundet.")

                # If shift has already been taken over by a colleague, block review/reversal
                if shift.employee_id != report.employee_id:
                    raise ConflictError(
                        "Beslutningen kan ikke ændres, da vagten allerede er "
                        "overtaget af en kollega.",
                        code="SICK_REPORT_SHIFT_CLAIMED",
                    )

                is_reversal = report.status in ("GODKENDT", "AFVIST")
                if is_reversal and (
                    report.reviewed_at is None
                    or (now_utc - report.reviewed_at) > REVERSAL_GRACE_WINDOW
                ):
                    raise ConflictError(
                        "Fortrydelsesfristen på 15 minutter er udløbet. "
                        "Beslutningen er nu endelig.",
                        code="REVERSAL_WINDOW_EXPIRED",
                    )

                # Idempotent repeat within grace window
                if report.status == target_status:
                    return _to_sick_report_item(report, viewer=actor)

                # Guard against approving if another active sick report already exists on this shift
                if target_status == "GODKENDT":
                    other_active = uow.sick_reports.get_active_for_shift(
                        shift.id, exclude_report_id=report.id
                    )
                    if other_active is not None:
                        raise ConflictError(
                            "Der findes allerede en anden aktiv sygemelding på denne vagt.",
                            code="SICK_REPORT_ALREADY_EXISTS",
                        )

                updated_report = uow.sick_reports.update_review_status(
                    report.id,
                    status=target_status,
                    reviewed_by=actor.id,
                    reviewed_at=now_utc,
                )
                assert updated_report is not None

                employees_list = uow.employees.list_all_with_competencies()
                employees_by_id = {emp.id: emp for emp in employees_list}
                shift_types_by_id = {
                    st.id: st for st in uow.store_settings.list_shift_types()
                }
                opening_hours = [
                    _to_opening_hour(oh)
                    for oh in uow.store_settings.get_opening_hours()
                ]

                date_str = self._fmt_date_da(shift.local_date)
                time_str = self._fmt_time_range_da(shift.starts_at, shift.ends_at)
                pending_notifs: list[NotificationInput] = []

                if target_status == "GODKENDT":
                    updated_shift = uow.schedules.update_shift(
                        shift.id,
                        is_sick_reported=True,
                        open_status="LEDIG_GRUNDET_SYGDOM",
                        increment_version=True,
                    )
                    assert updated_shift is not None
                    released_report = uow.sick_reports.mark_released(
                        updated_report.id,
                        released_by=actor.id,
                        released_as_open_at=now_utc,
                    )
                    assert released_report is not None
                    updated_report = released_report
                    st = shift_types_by_id.get(updated_shift.shift_type_id)
                    st_name = st.name_da if st is not None else "Vagt"
                    auto_release_meta = (updated_report, updated_shift, st_name)

                    gaps, warnings = self._evaluate_day_coverage_impact(
                        uow,
                        local_date=updated_shift.local_date,
                        employees_by_id=employees_by_id,
                        shift_types_by_id=shift_types_by_id,
                        opening_hours=opening_hours,
                    )

                    if report.employee_id != actor.id:
                        pending_notifs.append(
                            NotificationInput(
                                recipient_id=report.employee_id,
                                category="SWAP_AND_SICK",
                                title_da="Sygemelding godkendt",
                                body_da=(
                                    f"Din sygemelding for vagten d. {date_str} ({time_str}) "
                                    f"er godkendt og registreret som fravær."
                                ),
                                link_path="/utilgaengelighed",
                            )
                        )

                    # Alert managers if approving sick leave creates a keyholder or solo-Nyansat gap
                    if warnings:
                        summary = " ".join(w.message_da for w in warnings)
                        for mgr in employees_list:
                            if mgr.is_active and mgr.role == "BUTIKSCHEF":
                                pending_notifs.append(
                                    NotificationInput(
                                        recipient_id=mgr.id,
                                        category="SWAP_AND_SICK",
                                        title_da="Bemandingsadvarsel efter sygemelding",
                                        body_da=(
                                            f"Sygemeldingen d. {date_str} udløste krav om dækning: "
                                            f"{summary}"
                                        ),
                                        link_path="/planlaegger",
                                    )
                                )

                    ws_payload = {
                        "shift_id": str(updated_shift.id),
                        "schedule_id": str(updated_shift.schedule_id),
                        "local_date": updated_shift.local_date.isoformat(),
                        "is_sick_reported": updated_shift.is_sick_reported,
                        "open_status": updated_shift.open_status,
                        "sick_report_id": str(updated_report.id),
                        "sick_report_status": updated_report.status,
                        "released_as_open_at": (
                            updated_report.released_as_open_at.isoformat()
                            if updated_report.released_as_open_at is not None
                            else None
                        ),
                        "coverage_gap_count": len(gaps),
                        "compliance_warning_count": len(warnings),
                    }
                else:
                    # Target is AFVIST (either initial rejection or reversal of GODKENDT within 15m)
                    updated_shift = shift
                    if report.status == "GODKENDT":
                        reset_open = (
                            "NONE"
                            if shift.open_status == "LEDIG_GRUNDET_SYGDOM"
                            else None
                        )
                        reverted_shift = uow.schedules.update_shift(
                            shift.id,
                            is_sick_reported=False,
                            open_status=reset_open,
                            increment_version=True,
                        )
                        assert reverted_shift is not None
                        updated_shift = reverted_shift
                        cleared_report = uow.sick_reports.mark_released(
                            updated_report.id,
                            released_by=None,
                            released_as_open_at=None,
                        )
                        assert cleared_report is not None
                        updated_report = cleared_report

                        if report.employee_id != actor.id:
                            pending_notifs.append(
                                NotificationInput(
                                    recipient_id=report.employee_id,
                                    category="SWAP_AND_SICK",
                                    title_da="Sygemelding fortrudt af butikschef",
                                    body_da=(
                                        f"Butikschefen har ændret beslutningen på din "
                                        f"sygemelding d. {date_str} ({time_str}) til afvist. "
                                        f"Vagten er igen aktiv."
                                    ),
                                    link_path="/min-vagtplan",
                                )
                            )
                    else:
                        if report.employee_id != actor.id:
                            pending_notifs.append(
                                NotificationInput(
                                    recipient_id=report.employee_id,
                                    category="SWAP_AND_SICK",
                                    title_da="Sygemelding afvist",
                                    body_da=(
                                        f"Din sygemelding for vagten d. {date_str} "
                                        f"({time_str}) blev afvist af butikschefen. "
                                        f"Kontakt venligst butikschefen."
                                    ),
                                    link_path="/utilgaengelighed",
                                )
                            )

                    ws_payload = {
                        "shift_id": str(updated_shift.id),
                        "schedule_id": str(updated_shift.schedule_id),
                        "local_date": updated_shift.local_date.isoformat(),
                        "is_sick_reported": updated_shift.is_sick_reported,
                        "open_status": updated_shift.open_status,
                        "sick_report_id": str(updated_report.id),
                        "sick_report_status": updated_report.status,
                    }

                committed_notifications = self._persist_notifications(
                    uow, pending_notifs
                )
                result_item = _to_sick_report_item(updated_report, viewer=actor)
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        self._dispatch_notifications(committed_notifications)
        if auto_release_meta is not None:
            rel_report, rel_shift, rel_st_name = auto_release_meta
            notified_ids = self._dispatch_sick_release_notifications(
                actor,
                shift_id=rel_shift.id,
                shift_type_name_da=rel_st_name,
                local_date=rel_shift.local_date,
                starts_at=rel_shift.starts_at,
                ends_at=rel_shift.ends_at,
            )
            if ws_payload is not None:
                ws_payload["notified_employee_ids"] = [str(uid) for uid in notified_ids]
            result_item = _to_sick_report_item(
                rel_report,
                viewer=actor,
                eligible_colleagues_notified=len(notified_ids),
            )
        if ws_payload is not None:
            self._emit_realtime_event("shift.updated", None, ws_payload)

        return result_item

    def release_sick_shift(
        self,
        actor: AuthenticatedUser,
        sick_report_id: UUID,
    ) -> SickShiftReleaseResult:
        """One-click release of an approved sick shift as `LEDIG_GRUNDET_SYGDOM` (US-13, FR-023).

        - Verifies `actor.role == 'BUTIKSCHEF'` (`403` otherwise).
        - Verifies `sick_report.status == 'GODKENDT'` (`409` if `AFVENTER_CHEF` or `AFVIST`)
          and that the shift has not already been released, ended, or taken over.
        - Atomically sets `shifts.open_status = 'LEDIG_GRUNDET_SYGDOM'` and records
          `released_as_open_at = NOW()` + `released_by = actor.id` on `sick_reports`.
        - Evaluates all 7 labour-law and competency rules via
          `swap_service.get_eligible_colleagues` and dispatches urgent `SWAP_AND_SICK`
          notifications EXCLUSIVELY to eligible colleagues.
        - Broadcasts `shift.updated` over WebSocket (GDPR: zero health note in payload).
        """
        if actor.role != "BUTIKSCHEF":
            raise ForbiddenError()
        if self._swap_service is None:
            raise BodyShiftError("Vagtbytteservice er ikke tilgængelig.")

        now_utc = datetime.now(UTC)

        try:
            with self._uow_factory() as uow:
                report = uow.sick_reports.get_by_id(sick_report_id, for_update=True)
                if report is None:
                    raise NotFoundError("Sygemeldingen blev ikke fundet.")

                if report.status != "GODKENDT":
                    raise ConflictError(
                        "Sygemeldingen skal være godkendt, før vagten kan frigives "
                        "som Ledig grundet Sygdom.",
                        code="SICK_REPORT_NOT_APPROVED",
                    )

                shift = uow.schedules.get_shift(report.shift_id, for_update=True)
                if shift is None:
                    raise NotFoundError("Den tilknyttede vagt blev ikke fundet.")

                schedule = uow.schedules.get_schedule(shift.schedule_id)
                if schedule is None or schedule.status != "UDGIVET":
                    raise ConflictError(
                        "Kun vagter i en udgivet vagtplan kan frigives som ledige.",
                        code="SHIFT_NOT_PUBLISHED",
                    )

                if shift.ends_at <= now_utc:
                    raise ConflictError(
                        "Vagten er allerede afsluttet og kan ikke frigives.",
                        code="SHIFT_ALREADY_ENDED",
                    )

                if shift.employee_id != report.employee_id or not shift.is_sick_reported:
                    raise ConflictError(
                        "Vagten er allerede dækket eller ændret og kan ikke frigives.",
                        code="SICK_REPORT_SHIFT_CLAIMED",
                    )

                already_released = (
                    report.released_as_open_at is not None
                    and shift.open_status == "LEDIG_GRUNDET_SYGDOM"
                )
                if already_released:
                    updated_shift = shift
                    updated_report = report
                else:
                    if shift.open_status != "LEDIG_GRUNDET_SYGDOM":
                        updated_shift_res = uow.schedules.update_shift(
                            shift.id,
                            open_status="LEDIG_GRUNDET_SYGDOM",
                            increment_version=True,
                        )
                        assert updated_shift_res is not None
                        updated_shift = updated_shift_res
                    else:
                        updated_shift = shift

                    if report.released_as_open_at is None:
                        updated_report_res = uow.sick_reports.mark_released(
                            report.id,
                            released_by=actor.id,
                            released_as_open_at=now_utc,
                        )
                        assert updated_report_res is not None
                        updated_report = updated_report_res
                    else:
                        updated_report = report

                shift_types_by_id = {
                    st.id: st for st in uow.store_settings.list_shift_types()
                }
                employees_by_id = {
                    emp.id: emp for emp in uow.employees.list_all_with_competencies()
                }
                win_start = datetime.combine(
                    updated_shift.local_date - timedelta(days=1),
                    time.min,
                    tzinfo=self._tz,
                ).astimezone(UTC)
                win_end = datetime.combine(
                    updated_shift.local_date + timedelta(days=2),
                    time.min,
                    tzinfo=self._tz,
                ).astimezone(UTC)
                day_shifts = uow.schedules.list_shifts_in_window(
                    win_start,
                    win_end,
                    schedule_status="UDGIVET",
                )
                pending_confs = uow.schedules.list_change_confirmations(
                    status="AFVENTER_MEDARBEJDER"
                )
                pending_conf_id = next(
                    (c.id for c in pending_confs if c.shift_id == updated_shift.id),
                    None,
                )

                shift_detail = _enrich_shift(
                    updated_shift,
                    shift_types_by_id=shift_types_by_id,
                    employees_by_id=employees_by_id,
                    day_shifts=day_shifts,
                    pending_confirmation_id=pending_conf_id,
                )
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        # Evaluate 7-rule compliance + competency eligibility via SwapService (T083, T162)
        if already_released:
            notified_ids = self._find_eligible_colleagues_for_sick_shift(
                actor, shift_detail.id
            )
            report_item = _to_sick_report_item(
                updated_report,
                viewer=actor,
                eligible_colleagues_notified=len(notified_ids),
            )
            return SickShiftReleaseResult(
                sick_report=report_item,
                shift=shift_detail,
                notified_employee_ids=tuple(notified_ids),
            )

        notified_ids = self._dispatch_sick_release_notifications(
            actor,
            shift_id=shift_detail.id,
            shift_type_name_da=shift_detail.shift_type_name_da,
            local_date=shift_detail.local_date,
            starts_at=shift_detail.starts_at,
            ends_at=shift_detail.ends_at,
        )
        report_item = _to_sick_report_item(
            updated_report,
            viewer=actor,
            eligible_colleagues_notified=len(notified_ids),
        )

        self._emit_realtime_event(
            "shift.updated",
            None,
            {
                "shift_id": str(shift_detail.id),
                "schedule_id": str(shift_detail.schedule_id),
                "local_date": shift_detail.local_date.isoformat(),
                "is_sick_reported": shift_detail.is_sick_reported,
                "open_status": shift_detail.open_status,
                "sick_report_id": str(report_item.id),
                "sick_report_status": report_item.status,
                "released_as_open_at": (
                    report_item.released_as_open_at.isoformat()
                    if report_item.released_as_open_at is not None
                    else None
                ),
                "notified_employee_ids": [str(uid) for uid in notified_ids],
            },
        )

        return SickShiftReleaseResult(
            sick_report=report_item,
            shift=shift_detail,
            notified_employee_ids=tuple(notified_ids),
        )
