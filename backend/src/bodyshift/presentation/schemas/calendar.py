"""Pydantic v2 DTOs for personal `.ics` calendar sync (T062, US-07, FR-015).

Layer 1 (presentation) ONLY: matches `CalendarTokenResponse` in `contracts/openapi.yaml`.
"""

from __future__ import annotations

from pydantic import BaseModel


class CalendarTokenResponse(BaseModel):
    """Personal revocable `.ics` subscription and download URLs."""

    calendar_token: str
    subscription_url: str
    download_url: str
