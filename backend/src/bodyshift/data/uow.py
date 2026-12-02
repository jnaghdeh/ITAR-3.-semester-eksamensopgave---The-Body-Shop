"""Transactional UnitOfWork context manager over PostgreSQL ConnectionPool."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import ExitStack
from types import TracebackType
from typing import Any

import psycopg
from psycopg_pool import ConnectionPool, PoolClosed, PoolTimeout

from bodyshift.data.db import DataError, translate_db_error
from bodyshift.data.repositories.announcement_repo import AnnouncementRepository
from bodyshift.data.repositories.chat_repo import ChatRepository
from bodyshift.data.repositories.checklist_repo import ChecklistRepository
from bodyshift.data.repositories.employee_repo import EmployeeRepository
from bodyshift.data.repositories.notification_repo import NotificationRepository
from bodyshift.data.repositories.planning_repo import PlanningRepository
from bodyshift.data.repositories.schedule_repo import ScheduleRepository
from bodyshift.data.repositories.session_repo import SessionRepository
from bodyshift.data.repositories.sick_report_repo import SickReportRepository
from bodyshift.data.repositories.store_settings_repo import StoreSettingsRepository
from bodyshift.data.repositories.swap_repo import SwapRepository
from bodyshift.data.repositories.template_repo import TemplateRepository
from bodyshift.data.repositories.time_entry_repo import TimeEntryRepository


class UnitOfWork:
    """Manages one PostgreSQL connection and ACID transaction across repositories."""

    def __init__(self, pool: ConnectionPool[Any], *, timeout: float = 5.0) -> None:
        self._pool = pool
        self._timeout = timeout
        self._stack: ExitStack | None = None
        self._conn: psycopg.Connection[Any] | None = None
        self._active_token: object | None = None
        self._employees: EmployeeRepository | None = None
        self._planning: PlanningRepository | None = None
        self._schedules: ScheduleRepository | None = None
        self._sessions: SessionRepository | None = None
        self._store_settings: StoreSettingsRepository | None = None
        self._notifications: NotificationRepository | None = None
        self._swaps: SwapRepository | None = None
        self._sick_reports: SickReportRepository | None = None
        self._chat: ChatRepository | None = None
        self._announcements: AnnouncementRepository | None = None
        self._time_entries: TimeEntryRepository | None = None
        self._templates: TemplateRepository | None = None
        self._checklists: ChecklistRepository | None = None

    @property
    def conn(self) -> psycopg.Connection[Any]:
        if self._conn is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._conn

    @property
    def employees(self) -> EmployeeRepository:
        if self._employees is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._employees

    @property
    def planning(self) -> PlanningRepository:
        if self._planning is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._planning

    @property
    def schedules(self) -> ScheduleRepository:
        if self._schedules is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._schedules

    @property
    def sessions(self) -> SessionRepository:
        if self._sessions is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._sessions

    @property
    def store_settings(self) -> StoreSettingsRepository:
        if self._store_settings is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._store_settings

    @property
    def notifications(self) -> NotificationRepository:
        if self._notifications is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._notifications

    @property
    def swaps(self) -> SwapRepository:
        if self._swaps is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._swaps

    @property
    def sick_reports(self) -> SickReportRepository:
        if self._sick_reports is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._sick_reports

    @property
    def chat(self) -> ChatRepository:
        if self._chat is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._chat

    @property
    def announcements(self) -> AnnouncementRepository:
        if self._announcements is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._announcements

    @property
    def time_entries(self) -> TimeEntryRepository:
        if self._time_entries is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._time_entries

    @property
    def templates(self) -> TemplateRepository:
        if self._templates is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._templates

    @property
    def checklists(self) -> ChecklistRepository:
        if self._checklists is None:
            raise RuntimeError("UnitOfWork must be used as an active context manager.")
        return self._checklists

    def __enter__(self) -> UnitOfWork:
        if self._stack is not None:
            raise RuntimeError("UnitOfWork is already active and cannot be re-entered.")

        stack = ExitStack()
        try:
            conn = stack.enter_context(self._pool.connection(timeout=self._timeout))
            stack.enter_context(conn.transaction())
        except Exception as exc:
            stack.close()
            if isinstance(exc, DataError):
                raise
            if isinstance(
                exc, (psycopg.Error, PoolTimeout, PoolClosed, TimeoutError, OSError)
            ):
                raise translate_db_error(exc) from exc
            raise

        tx_token = object()
        self._stack = stack
        self._conn = conn
        self._active_token = tx_token

        def _bound_conn() -> psycopg.Connection[Any]:
            if self._conn is None or self._active_token is not tx_token:
                raise RuntimeError(
                    "UnitOfWork transaction has ended; connection has been released."
                )
            return self._conn

        self._employees = EmployeeRepository(_bound_conn)
        self._planning = PlanningRepository(_bound_conn)
        self._schedules = ScheduleRepository(_bound_conn)
        self._sessions = SessionRepository(_bound_conn)
        self._store_settings = StoreSettingsRepository(_bound_conn)
        self._notifications = NotificationRepository(_bound_conn)
        self._swaps = SwapRepository(_bound_conn)
        self._sick_reports = SickReportRepository(_bound_conn)
        self._chat = ChatRepository(_bound_conn)
        self._announcements = AnnouncementRepository(_bound_conn)
        self._time_entries = TimeEntryRepository(_bound_conn)
        self._templates = TemplateRepository(_bound_conn)
        self._checklists = ChecklistRepository(_bound_conn)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        stack = self._stack
        self._stack = None
        self._conn = None
        self._active_token = None
        self._employees = None
        self._planning = None
        self._schedules = None
        self._sessions = None
        self._store_settings = None
        self._notifications = None
        self._swaps = None
        self._sick_reports = None
        self._chat = None
        self._announcements = None
        self._time_entries = None
        self._templates = None
        self._checklists = None
        if stack is None:
            return False
        try:
            return bool(stack.__exit__(exc_type, exc, tb))
        except Exception as exit_exc:
            if isinstance(exit_exc, DataError):
                raise
            if isinstance(
                exit_exc, (psycopg.Error, PoolTimeout, PoolClosed, TimeoutError, OSError)
            ):
                raise translate_db_error(exit_exc) from exit_exc
            raise


UnitOfWorkFactory = Callable[[], UnitOfWork]


def make_uow_factory(
    pool: ConnectionPool[Any],
    *,
    timeout: float = 5.0,
) -> UnitOfWorkFactory:
    """Return a factory creating fresh transactional UnitOfWork instances."""

    def _factory() -> UnitOfWork:
        return UnitOfWork(pool, timeout=timeout)

    return _factory
