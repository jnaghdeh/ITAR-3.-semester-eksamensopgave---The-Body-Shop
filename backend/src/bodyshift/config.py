"""Environment configuration loader for BodyShift backend.

Zero hardcoded credentials: secrets and local dev defaults are injected via environment
variables (see `.env.example` and `docker-compose.yml`).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_SESSION_COOKIE_NAME = "bodyshift_session"
DEFAULT_VAPID_SUBJECT = "mailto:admin@bodyshift.local"
DEFAULT_STORE_TIMEZONE = "Europe/Copenhagen"


def _parse_bool(raw: str | None, default: bool, *, name: str) -> bool:
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if not normalized:
        return default
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(
        f"{name} must be a valid boolean (true/false/1/0/yes/no/on/off), got {raw!r}"
    )


def _parse_positive_int(raw: str | None, default: int, *, name: str) -> int:
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer, got {value}")
    return value


def _parse_non_empty(raw: str | None, default: str, *, name: str) -> str:
    if raw is None:
        return default
    value = raw.strip()
    if not value:
        raise ValueError(f"{name} must not be empty.")
    return value


def _parse_database_url(raw: str | None) -> str:
    value = (raw or "").strip()
    if not value:
        raise ValueError("DATABASE_URL must be set to a valid PostgreSQL connection URI.")
    if not value.startswith(("postgresql://", "postgres://")):
        raise ValueError(
            "DATABASE_URL must start with 'postgresql://' or 'postgres://'."
        )
    return value


def _parse_cookie_name(raw: str | None) -> str:
    name = _parse_non_empty(raw, DEFAULT_SESSION_COOKIE_NAME, name="SESSION_COOKIE_NAME")
    if any(ch.isspace() or ch in ";,=" for ch in name):
        raise ValueError(f"SESSION_COOKIE_NAME contains invalid characters: {name!r}")
    return name


def _parse_vapid_subject(raw: str | None) -> str:
    subject = _parse_non_empty(raw, DEFAULT_VAPID_SUBJECT, name="VAPID_SUBJECT")
    if not subject.startswith(("mailto:", "https://")):
        raise ValueError("VAPID_SUBJECT must start with 'mailto:' or 'https://'.")
    return subject


def _parse_timezone(raw: str | None) -> str:
    tz_name = _parse_non_empty(raw, DEFAULT_STORE_TIMEZONE, name="STORE_TIMEZONE")
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"STORE_TIMEZONE is not a valid IANA timezone: {tz_name!r}") from exc
    return tz_name


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime application settings loaded from environment variables."""

    database_url: str
    session_cookie_name: str = DEFAULT_SESSION_COOKIE_NAME
    session_cookie_secure: bool = False
    session_ttl_days: int = 7
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = DEFAULT_VAPID_SUBJECT
    seed_dev_password: str = ""
    store_timezone: str = DEFAULT_STORE_TIMEZONE


def load_settings() -> Settings:
    """Build a fresh validated Settings instance from the current process environment."""
    return Settings(
        database_url=_parse_database_url(os.getenv("DATABASE_URL")),
        session_cookie_name=_parse_cookie_name(os.getenv("SESSION_COOKIE_NAME")),
        session_cookie_secure=_parse_bool(
            os.getenv("SESSION_COOKIE_SECURE"),
            False,
            name="SESSION_COOKIE_SECURE",
        ),
        session_ttl_days=_parse_positive_int(
            os.getenv("SESSION_TTL_DAYS"),
            7,
            name="SESSION_TTL_DAYS",
        ),
        vapid_public_key=os.getenv("VAPID_PUBLIC_KEY", "").strip(),
        vapid_private_key=os.getenv("VAPID_PRIVATE_KEY", "").strip(),
        vapid_subject=_parse_vapid_subject(os.getenv("VAPID_SUBJECT")),
        seed_dev_password=os.getenv("SEED_DEV_PASSWORD", ""),
        store_timezone=_parse_timezone(os.getenv("STORE_TIMEZONE")),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings (call get_settings.cache_clear() in tests)."""
    return load_settings()
