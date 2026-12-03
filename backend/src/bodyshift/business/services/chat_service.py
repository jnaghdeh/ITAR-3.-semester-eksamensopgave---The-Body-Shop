"""Contextual shift chat, direct takeover & thread messaging service (T089, US-14).

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
Enforces:
- `FR-024` contextual `SHIFT` thread access control:
  - Open shifts (`open_status != 'NONE'`): all active store staff & `BUTIKSCHEF` may view and post.
  - Assigned non-open shifts (`open_status == 'NONE'`): posting is strictly limited to the
    assigned employee, `BUTIKSCHEF`, and colleagues involved in an active swap/handover request
    (`AFVENTER_KOLLEGA`, `AFVENTER_CHEF`) on that shift; history remains readable to involved
    participants (including approved swap participants and prior thread members) and `BUTIKSCHEF`.
  - Uninvolved colleagues receive `403 Forbidden` and are strictly excluded from `chat.message`
    WebSocket broadcasts (`contracts/realtime-and-external-interfaces.md`).
- Read-only archive enforcement: once `NOW() >= shift.ends_at`, posting returns `409 Conflict`.
- Atomic *"Overtag"* (`takeover_from_shift_thread`): validates open shift, delegates full
  7-rule compliance verification to `SwapService.create_swap_request`, persists a linked
  `SHIFT_TAKEOVER_REQUEST` message (`swap_requests.initiated_from_chat_message_id`) inside the
  same ACID `UnitOfWork`, and broadcasts both `swap.updated` and `chat.message`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from bodyshift.business.exceptions import (
    BodyShiftError,
    ComplianceViolationError,
    ConflictError,
    DatabaseUnavailableError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from bodyshift.business.models import (
    AuthenticatedUser,
    ChatMessageItem,
    ChatReadReceiptItem,
    ChatShiftContextData,
    ChatThreadItem,
    ColleagueSummary,
    NotificationInput,
    NotificationItem,
    SwapRequestItem,
)
from bodyshift.business.services.notification_service import NotificationService
from bodyshift.business.services.swap_service import SwapService
from bodyshift.data.db import DataError, DataUnavailableError
from bodyshift.data.records import (
    ChatMessageRecord,
    ChatThreadMemberRecord,
    ChatThreadRecord,
    EmployeeRecord,
    ShiftRecord,
    ShiftTypeRecord,
)
from bodyshift.data.uow import UnitOfWork, UnitOfWorkFactory

ACTIVE_SWAP_STATUSES: tuple[str, ...] = ("AFVENTER_KOLLEGA", "AFVENTER_CHEF")
HISTORY_SWAP_STATUSES: tuple[str, ...] = ("AFVENTER_KOLLEGA", "AFVENTER_CHEF", "GODKENDT")
MIN_MESSAGE_LENGTH = 1
MAX_MESSAGE_LENGTH = 2000


def _to_colleague_summary(record: EmployeeRecord) -> ColleagueSummary:
    return ColleagueSummary(
        id=record.id,
        full_name=record.full_name,
        role=record.role,
        competencies=record.competencies,
        is_active=record.is_active,
    )


def _to_message_item(
    record: ChatMessageRecord,
    *,
    fallback_sender_name: str = "Medarbejder",
) -> ChatMessageItem:
    return ChatMessageItem(
        id=record.id,
        thread_id=record.thread_id,
        sender_id=record.sender_id,
        sender_name=record.sender_name or fallback_sender_name,
        body=record.body,
        message_kind=record.message_kind,
        created_at=record.created_at,
    )


class ChatService:
    """Use-case service for contextual shift chat and thread messaging (US-14 / US-16)."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        swap_service: SwapService,
        notification_service: NotificationService | None = None,
        store_timezone: str = "Europe/Copenhagen",
    ) -> None:
        self._uow_factory = uow_factory
        self._swap_service = swap_service
        self._notification_service = notification_service
        self._store_timezone = store_timezone
        self._tz = ZoneInfo(store_timezone)

    def _emit_ws_event(
        self,
        event: str,
        recipient_ids: Sequence[UUID] | None,
        data: dict[str, Any],
    ) -> None:
        if self._notification_service is not None:
            self._notification_service.emit_realtime_event(event, recipient_ids, data)

    def _build_shift_context(
        self,
        shift: ShiftRecord,
        shift_types: Mapping[UUID, ShiftTypeRecord],
    ) -> ChatShiftContextData:
        st = shift_types.get(shift.shift_type_id)
        return ChatShiftContextData(
            shift_id=shift.id,
            local_date=shift.local_date,
            starts_at=shift.starts_at,
            ends_at=shift.ends_at,
            shift_type_name_da=st.name_da if st is not None else "Vagt",
            color_hex=st.color_hex if st is not None else "#1B5E20",
            open_status=shift.open_status,
        )

    def _build_thread_item(
        self,
        thread: ChatThreadRecord,
        *,
        members_records: Sequence[ChatThreadMemberRecord],
        employees: Mapping[UUID, EmployeeRecord],
        shift: ShiftRecord | None = None,
        shift_types: Mapping[UUID, ShiftTypeRecord] | None = None,
        last_message: ChatMessageRecord | None = None,
    ) -> ChatThreadItem:
        member_summaries: list[ColleagueSummary] = []
        receipts: list[ChatReadReceiptItem] = []
        seen: set[UUID] = set()
        for mem in members_records:
            if mem.employee_id in seen:
                continue
            emp = employees.get(mem.employee_id)
            if emp is not None:
                seen.add(mem.employee_id)
                member_summaries.append(_to_colleague_summary(emp))
                if mem.last_read_at is not None:
                    receipts.append(
                        ChatReadReceiptItem(
                            employee_id=emp.id,
                            employee_name=emp.full_name,
                            last_read_at=mem.last_read_at,
                        )
                    )
        member_summaries.sort(key=lambda m: m.full_name.lower())
        receipts.sort(key=lambda r: r.last_read_at, reverse=True)

        shift_ctx = (
            self._build_shift_context(shift, shift_types)
            if thread.thread_type == "SHIFT" and shift is not None and shift_types is not None
            else None
        )

        return ChatThreadItem(
            id=thread.id,
            thread_type=thread.thread_type,
            title=thread.title,
            shift_context=shift_ctx,
            members=tuple(member_summaries),
            created_at=thread.created_at,
            last_message=_to_message_item(last_message) if last_message is not None else None,
            read_receipts=tuple(receipts),
        )

    def _chat_message_ws_payload(
        self,
        msg: ChatMessageItem,
        *,
        thread: ChatThreadRecord,
    ) -> dict[str, Any]:
        return {
            "id": str(msg.id),
            "thread_id": str(msg.thread_id),
            "thread_type": thread.thread_type,
            "shift_id": str(thread.shift_id) if thread.shift_id is not None else None,
            "sender_id": str(msg.sender_id),
            "sender_name": msg.sender_name,
            "body": msg.body,
            "message_kind": msg.message_kind,
            "created_at": msg.created_at.isoformat(),
        }

    def _active_swap_participant_ids(self, uow: UnitOfWork, shift_id: UUID) -> set[UUID]:
        swaps = uow.swaps.list_pending_for_shift(shift_id)
        ids: set[UUID] = set()
        for swap in swaps:
            ids.add(swap.requester_id)
            ids.add(swap.target_employee_id)
        return ids

    def _history_swap_participant_ids(self, uow: UnitOfWork, shift_id: UUID) -> set[UUID]:
        swaps = uow.swaps.list_for_shift(shift_id, statuses=HISTORY_SWAP_STATUSES)
        ids: set[UUID] = set()
        for swap in swaps:
            ids.add(swap.requester_id)
            ids.add(swap.target_employee_id)
        return ids

    def _can_view_shift_thread(
        self,
        uow: UnitOfWork,
        caller: AuthenticatedUser,
        shift: ShiftRecord,
        thread_id: UUID | None,
    ) -> bool:
        """Check `FR-024` read/open access on a published shift's contextual chat."""
        if caller.role == "BUTIKSCHEF":
            return True
        if shift.open_status != "NONE":
            return True
        if shift.employee_id == caller.id:
            return True
        if caller.id in self._history_swap_participant_ids(uow, shift.id):
            return True
        return bool(thread_id is not None and uow.chat.is_thread_member(thread_id, caller.id))

    def _can_post_in_shift_thread(
        self,
        uow: UnitOfWork,
        caller: AuthenticatedUser,
        shift: ShiftRecord,
    ) -> bool:
        """Check `FR-024` active posting access on an ongoing/upcoming published shift."""
        if caller.role == "BUTIKSCHEF":
            return True
        if shift.open_status != "NONE":
            return True
        if shift.employee_id == caller.id:
            return True
        return caller.id in self._active_swap_participant_ids(uow, shift.id)

    def _shift_ws_recipients(
        self,
        uow: UnitOfWork,
        shift: ShiftRecord,
        employees: Mapping[UUID, EmployeeRecord],
    ) -> list[UUID]:
        """Compute exact authorised `chat.message` WebSocket recipients per realtime contract."""
        if shift.open_status != "NONE":
            return sorted(
                (emp.id for emp in employees.values() if emp.is_active),
                key=str,
            )

        recipients: set[UUID] = {
            emp.id for emp in employees.values() if emp.is_active and emp.role == "BUTIKSCHEF"
        }
        if shift.employee_id is not None:
            assigned = employees.get(shift.employee_id)
            if assigned is not None and assigned.is_active:
                recipients.add(assigned.id)
        for participant_id in self._active_swap_participant_ids(uow, shift.id):
            emp = employees.get(participant_id)
            if emp is not None and emp.is_active:
                recipients.add(emp.id)
        return sorted(recipients, key=str)

    def _require_published_shift(
        self,
        uow: UnitOfWork,
        caller: AuthenticatedUser,
        shift_id: UUID,
    ) -> ShiftRecord:
        shift = uow.schedules.get_shift(shift_id)
        if shift is None:
            raise NotFoundError("Vagten blev ikke fundet.")
        schedule = uow.schedules.get_schedule(shift.schedule_id)
        if schedule is None:
            raise NotFoundError("Vagtplanen blev ikke fundet.")
        if schedule.status != "UDGIVET":
            if caller.role != "BUTIKSCHEF":
                raise ForbiddenError(
                    "Vagtplankladder er ikke synlige, før butikschefen udgiver planen.",
                    code="FORBIDDEN_DRAFT",
                )
            raise ConflictError(
                "Vagtchat kan kun åbnes for vagter i en udgivet vagtplan.",
                code="SHIFT_NOT_PUBLISHED",
            )
        return shift

    def list_threads(self, caller: AuthenticatedUser) -> list[ChatThreadItem]:
        """List accessible store group, 1-to-1, and contextual shift chat threads."""
        try:
            with self._uow_factory() as uow:
                # Ensure the singleton store group thread always exists
                uow.chat.get_store_group_thread()
                threads = uow.chat.list_threads_for_employee(
                    caller.id,
                    include_all_shift_threads=(caller.role == "BUTIKSCHEF"),
                )
                if not threads:
                    return []

                employees = {emp.id: emp for emp in uow.employees.list_all_with_competencies()}
                shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}
                thread_ids = [t.id for t in threads]
                members_by_thread = uow.chat.list_members_for_threads(thread_ids)
                latest_by_thread = uow.chat.list_latest_messages_for_threads(thread_ids)

                items: list[ChatThreadItem] = []
                for thread in threads:
                    shift: ShiftRecord | None = None
                    if thread.thread_type == "SHIFT" and thread.shift_id is not None:
                        shift = uow.schedules.get_shift(thread.shift_id)
                        if shift is None:
                            continue
                    items.append(
                        self._build_thread_item(
                            thread,
                            members_records=members_by_thread.get(thread.id, ()),
                            employees=employees,
                            shift=shift,
                            shift_types=shift_types,
                            last_message=latest_by_thread.get(thread.id),
                        )
                    )
                return items
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def open_or_create_thread(
        self,
        caller: AuthenticatedUser,
        *,
        thread_type: str,
        shift_id: UUID | None = None,
        other_employee_id: UUID | None = None,
    ) -> ChatThreadItem:
        """Open or create a contextual `SHIFT` thread (or `DIRECT_1_TO_1` thread)."""
        if thread_type not in ("SHIFT", "DIRECT_1_TO_1"):
            raise ValidationError("Ugyldig chattrådstype.")

        try:
            with self._uow_factory() as uow:
                employees = {emp.id: emp for emp in uow.employees.list_all_with_competencies()}
                shift_types = {st.id: st for st in uow.store_settings.list_shift_types()}

                if thread_type == "SHIFT":
                    if shift_id is None:
                        raise ValidationError(
                            "Angiv venligst hvilken vagt chattråden skal tilknyttes."
                        )
                    shift = self._require_published_shift(uow, caller, shift_id)
                    existing = uow.chat.get_shift_thread_by_shift_id(shift.id)
                    if not self._can_view_shift_thread(
                        uow,
                        caller,
                        shift,
                        existing.id if existing is not None else None,
                    ):
                        raise ForbiddenError(
                            "Du har ikke adgang til vagtchatten for denne vagt. "
                            "Vagtchat på tildelte vagter er kun tilgængelig for vagtens "
                            "medarbejder, butikschefen og kolleger i et aktivt vagtbytte.",
                            code="FORBIDDEN_SHIFT_CHAT",
                        )

                    st = shift_types.get(shift.shift_type_id)
                    st_name = st.name_da if st is not None else "Vagt"
                    default_title = f"Vagtchat – {st_name} ({shift.local_date.strftime('%d/%m')})"

                    initial_members: list[UUID] = []
                    if shift.employee_id is not None:
                        initial_members.append(shift.employee_id)
                    if caller.role == "BUTIKSCHEF" or shift.employee_id == caller.id:
                        initial_members.append(caller.id)
                    active_swap_ids = self._active_swap_participant_ids(uow, shift.id)
                    if caller.id in active_swap_ids:
                        initial_members.append(caller.id)

                    thread = uow.chat.get_or_create_shift_thread(
                        shift.id,
                        title=default_title,
                        member_ids=initial_members,
                    )
                    members = uow.chat.list_thread_members(thread.id)
                    latest_by_thread = uow.chat.list_latest_messages_for_threads([thread.id])
                    return self._build_thread_item(
                        thread,
                        members_records=members,
                        employees=employees,
                        shift=shift,
                        shift_types=shift_types,
                        last_message=latest_by_thread.get(thread.id),
                    )

                # DIRECT_1_TO_1
                if other_employee_id is None:
                    raise ValidationError("Vælg en kollega for at starte en direkte besked.")
                if other_employee_id == caller.id:
                    raise ValidationError("Du kan ikke oprette en direkte samtale med dig selv.")
                other_emp = employees.get(other_employee_id)
                if other_emp is None:
                    raise NotFoundError("Den valgte kollega blev ikke fundet.")
                if not other_emp.is_active:
                    raise ConflictError(
                        "Den valgte kollega er ikke længere aktiv.",
                        code="TARGET_INACTIVE",
                    )

                thread = uow.chat.get_or_create_direct_thread(caller.id, other_employee_id)
                members = uow.chat.list_thread_members(thread.id)
                latest_by_thread = uow.chat.list_latest_messages_for_threads([thread.id])
                return self._build_thread_item(
                    thread,
                    members_records=members,
                    employees=employees,
                    last_message=latest_by_thread.get(thread.id),
                )
        except (ConflictError, ForbiddenError, NotFoundError, ValidationError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def list_messages(
        self,
        caller: AuthenticatedUser,
        thread_id: UUID,
    ) -> list[ChatMessageItem]:
        """Return ordered messages for `thread_id` after enforcing thread access control."""
        read_ws_recipients: list[UUID] = []
        read_ws_payload: dict[str, Any] | None = None

        try:
            with self._uow_factory() as uow:
                thread = uow.chat.get_thread(thread_id)
                if thread is None:
                    raise NotFoundError("Chattråden blev ikke fundet.")

                employees = {emp.id: emp for emp in uow.employees.list_all_with_competencies()}
                marked_member: ChatThreadMemberRecord | None = None

                if thread.thread_type == "SHIFT":
                    if thread.shift_id is None:
                        raise NotFoundError("Vagten for chattråden blev ikke fundet.")
                    shift = self._require_published_shift(uow, caller, thread.shift_id)
                    if not self._can_view_shift_thread(uow, caller, shift, thread.id):
                        raise ForbiddenError(
                            "Du har ikke adgang til vagtchatten for denne vagt.",
                            code="FORBIDDEN_SHIFT_CHAT",
                        )
                    if uow.chat.is_thread_member(thread.id, caller.id):
                        marked_member = uow.chat.mark_thread_read(thread.id, caller.id)
                        read_ws_recipients = self._shift_ws_recipients(uow, shift, employees)
                elif thread.thread_type == "DIRECT_1_TO_1":
                    if not uow.chat.is_thread_member(thread.id, caller.id):
                        raise ForbiddenError(
                            "Du har ikke adgang til denne direkte samtale.",
                            code="FORBIDDEN_DIRECT_CHAT",
                        )
                    marked_member = uow.chat.mark_thread_read(thread.id, caller.id)
                    members = uow.chat.list_thread_members(thread.id)
                    read_ws_recipients = sorted(
                        (
                            m.employee_id
                            for m in members
                            if m.employee_id in employees and employees[m.employee_id].is_active
                        ),
                        key=str,
                    )
                else:
                    # STORE_GROUP
                    marked_member = uow.chat.mark_thread_read(thread.id, caller.id)
                    read_ws_recipients = sorted(
                        (emp.id for emp in employees.values() if emp.is_active),
                        key=str,
                    )

                if marked_member is not None and marked_member.last_read_at is not None:
                    read_ws_payload = {
                        "thread_id": str(thread.id),
                        "employee_id": str(caller.id),
                        "employee_name": caller.full_name,
                        "last_read_at": marked_member.last_read_at.isoformat(),
                    }

                # Synchronise unread notification bell count immediately (FR-026, T145)
                uow.notifications.mark_chat_notifications_read(
                    caller.id,
                    thread_id=thread.id,
                )

                records = uow.chat.list_messages(thread.id)
                result = [_to_message_item(rec) for rec in records]
        except (ConflictError, ForbiddenError, NotFoundError, ValidationError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        if read_ws_payload is not None and read_ws_recipients:
            self._emit_ws_event("chat.read", read_ws_recipients, read_ws_payload)
        return result

    def send_message(
        self,
        caller: AuthenticatedUser,
        thread_id: UUID,
        *,
        body: str,
        now_utc: datetime | None = None,
    ) -> ChatMessageItem:
        """Persist a chat message, enforce archive/access rules, and broadcast `chat.message`."""
        cleaned = body.strip()
        if not cleaned:
            raise ValidationError("Beskeden må ikke være tom.")
        if len(cleaned) > MAX_MESSAGE_LENGTH:
            raise ValidationError("Beskeden må højst indeholde 2000 tegn.")

        ref_now = now_utc or datetime.now(UTC)
        preview = cleaned if len(cleaned) <= 160 else f"{cleaned[:157]}…"
        persisted_notifications: list[NotificationItem] = []

        try:
            with self._uow_factory() as uow:
                thread = uow.chat.get_thread(thread_id)
                if thread is None:
                    raise NotFoundError("Chattråden blev ikke fundet.")

                employees = {emp.id: emp for emp in uow.employees.list_all_with_competencies()}
                ws_recipients: list[UUID]
                notif_inputs: list[NotificationInput] = []

                if thread.thread_type == "SHIFT":
                    if thread.shift_id is None:
                        raise NotFoundError("Vagten for chattråden blev ikke fundet.")
                    shift = self._require_published_shift(uow, caller, thread.shift_id)

                    # Enforce access control (403) before read-only archive lock (409)
                    if not self._can_view_shift_thread(uow, caller, shift, thread.id):
                        raise ForbiddenError(
                            "Du har ikke adgang til at skrive i vagtchatten for denne vagt.",
                            code="FORBIDDEN_SHIFT_CHAT",
                        )
                    if ref_now >= shift.ends_at:
                        raise ConflictError(
                            "Vagten er afsluttet. Vagtchatten er nu et skrivebeskyttet arkiv, "
                            "og der kan ikke sendes nye beskeder.",
                            code="SHIFT_CHAT_ARCHIVED",
                        )
                    if not self._can_post_in_shift_thread(uow, caller, shift):
                        raise ForbiddenError(
                            "Du kan ikke længere skrive nye beskeder i denne vagtchat, men "
                            "historikken er fortsat læsbar for dig.",
                            code="FORBIDDEN_SHIFT_CHAT",
                        )

                    uow.chat.add_thread_members(thread.id, (caller.id,))
                    created = uow.chat.create_message(
                        thread.id,
                        caller.id,
                        cleaned,
                        message_kind="TEXT",
                    )
                    uow.chat.mark_thread_read(thread.id, caller.id, read_at=created.created_at)
                    ws_recipients = self._shift_ws_recipients(uow, shift, employees)

                elif thread.thread_type == "DIRECT_1_TO_1":
                    if not uow.chat.is_thread_member(thread.id, caller.id):
                        raise ForbiddenError(
                            "Du har ikke adgang til at skrive i denne direkte samtale.",
                            code="FORBIDDEN_DIRECT_CHAT",
                        )
                    created = uow.chat.create_message(
                        thread.id,
                        caller.id,
                        cleaned,
                        message_kind="TEXT",
                    )
                    uow.chat.mark_thread_read(thread.id, caller.id, read_at=created.created_at)
                    members = uow.chat.list_thread_members(thread.id)
                    ws_recipients = sorted(
                        (
                            m.employee_id
                            for m in members
                            if m.employee_id in employees and employees[m.employee_id].is_active
                        ),
                        key=str,
                    )
                    notif_inputs = [
                        NotificationInput(
                            recipient_id=recipient_id,
                            category="DIRECT_CHAT",
                            title_da=f"Ny besked fra {caller.full_name}",
                            body_da=preview,
                            link_path=f"/chat?threadId={thread.id}",
                        )
                        for recipient_id in ws_recipients
                        if recipient_id != caller.id
                    ]

                else:
                    # STORE_GROUP
                    uow.chat.add_thread_members(thread.id, (caller.id,))
                    created = uow.chat.create_message(
                        thread.id,
                        caller.id,
                        cleaned,
                        message_kind="TEXT",
                    )
                    uow.chat.mark_thread_read(thread.id, caller.id, read_at=created.created_at)
                    ws_recipients = sorted(
                        (emp.id for emp in employees.values() if emp.is_active),
                        key=str,
                    )
                    notif_inputs = [
                        NotificationInput(
                            recipient_id=recipient_id,
                            category="GROUP_CHAT",
                            title_da=f"Butikschat · {caller.full_name}",
                            body_da=preview,
                            link_path=f"/chat?threadId={thread.id}",
                        )
                        for recipient_id in ws_recipients
                        if recipient_id != caller.id
                    ]

                if notif_inputs and self._notification_service is not None:
                    persisted_notifications = self._notification_service.persist_in_uow(
                        uow,
                        notif_inputs,
                    )

                item = _to_message_item(created, fallback_sender_name=caller.full_name)
                ws_payload = self._chat_message_ws_payload(item, thread=thread)
        except (ConflictError, ForbiddenError, NotFoundError, ValidationError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        self._emit_ws_event("chat.message", ws_recipients, ws_payload)
        if persisted_notifications and self._notification_service is not None:
            self._notification_service.dispatch_notifications(persisted_notifications)
        return item

    def takeover_from_shift_thread(
        self,
        caller: AuthenticatedUser,
        thread_id: UUID,
        *,
        now_utc: datetime | None = None,
    ) -> SwapRequestItem:
        """Trigger *"Overtag"* inside an open-shift contextual chat thread (`US-14`, `FR-024`).

        Validates the shift is open, delegates full 7-rule compliance verification and
        `AFVENTER_CHEF` swap creation to `SwapService.create_swap_request`, atomically
        persists a `SHIFT_TAKEOVER_REQUEST` chat message linked via
        `swap_requests.initiated_from_chat_message_id`, and broadcasts both
        `swap.updated` and `chat.message`.
        """
        ref_now = now_utc or datetime.now(UTC)

        try:
            with self._uow_factory() as uow:
                thread = uow.chat.get_thread(thread_id)
                if thread is None:
                    raise NotFoundError("Chattråden blev ikke fundet.")
                if thread.thread_type != "SHIFT" or thread.shift_id is None:
                    raise ConflictError(
                        "Overtagelse af vagt kan kun udløses fra en kontekstbaseret vagtchat.",
                        code="NOT_SHIFT_THREAD",
                    )
                shift = self._require_published_shift(uow, caller, thread.shift_id)
                if shift.open_status == "NONE":
                    raise ConflictError(
                        "Denne vagt er ikke opslået under Ledige vagter og kan derfor ikke "
                        "overtages direkte fra vagtchatten.",
                        code="SHIFT_NOT_OPEN",
                    )
                if ref_now >= shift.ends_at:
                    raise ConflictError(
                        "Vagten er afsluttet og kan ikke længere overtages.",
                        code="SHIFT_CHAT_ARCHIVED",
                    )
                if ref_now >= shift.starts_at:
                    raise ConflictError(
                        "Vagten er allerede startet og kan ikke længere overtages.",
                        code="SHIFT_ALREADY_STARTED",
                    )
                request_type = (
                    "SICK_SHIFT_CLAIM"
                    if shift.open_status == "LEDIG_GRUNDET_SYGDOM"
                    else "OPEN_SHIFT_CLAIM"
                )
        except (ConflictError, ForbiddenError, NotFoundError, ValidationError):
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

        captured_message: list[tuple[ChatMessageItem, list[UUID]]] = []

        def _insert_takeover_message(
            uow: UnitOfWork,
            source_shift: ShiftRecord,
            employees: Mapping[UUID, EmployeeRecord],
        ) -> UUID:
            uow.chat.add_thread_members(thread.id, (caller.id,))
            start_local = source_shift.starts_at.astimezone(self._tz).strftime("%H:%M")
            end_local = source_shift.ends_at.astimezone(self._tz).strftime("%H:%M")
            date_str = source_shift.local_date.strftime("%d/%m/%Y")
            msg_body = (
                f"{caller.full_name} har klikket 'Overtag' på vagten d. {date_str} "
                f"({start_local}–{end_local}). Anmodningen er forhåndsvalideret og "
                "afventer nu butikschefens godkendelse."
            )
            created_msg = uow.chat.create_message(
                thread.id,
                caller.id,
                msg_body,
                message_kind="SHIFT_TAKEOVER_REQUEST",
            )
            uow.chat.mark_thread_read(thread.id, caller.id, read_at=created_msg.created_at)
            msg_item = _to_message_item(created_msg, fallback_sender_name=caller.full_name)
            ws_recipients = self._shift_ws_recipients(uow, source_shift, employees)
            captured_message.append((msg_item, ws_recipients))
            return created_msg.id

        try:
            swap_item = self._swap_service.create_swap_request(
                caller,
                request_type=request_type,
                source_shift_id=shift.id,
                note="Overtagelse anmodet direkte fra vagtchat.",
                before_insert_hook=_insert_takeover_message,
                now_utc=ref_now,
            )
        except (
            ComplianceViolationError,
            ConflictError,
            ForbiddenError,
            NotFoundError,
            ValidationError,
        ):
            raise

        if captured_message:
            msg_item, ws_recipients = captured_message[-1]
            self._emit_ws_event(
                "chat.message",
                ws_recipients,
                self._chat_message_ws_payload(msg_item, thread=thread),
            )

        return swap_item
