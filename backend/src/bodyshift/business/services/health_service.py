"""Health check service wrapping the data-layer PostgreSQL connectivity probe.

Layer 2 (business) ONLY: prevents presentation from bypassing business to call data/db.py.
"""

from __future__ import annotations

from collections.abc import Callable

from bodyshift.business.exceptions import DatabaseUnavailableError
from bodyshift.business.models import HealthStatus
from bodyshift.data.db import DataUnavailableError


class HealthService:
    """Verifies backend readiness and PostgreSQL connectivity."""

    def __init__(self, db_health_probe: Callable[[], bool]) -> None:
        self._db_health_probe = db_health_probe

    def check_health(self) -> HealthStatus:
        """Probe PostgreSQL and return HealthStatus or raise DatabaseUnavailableError."""
        try:
            healthy = self._db_health_probe()
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc

        if not healthy:
            raise DatabaseUnavailableError()

        return HealthStatus(status="ok", database="connected")
