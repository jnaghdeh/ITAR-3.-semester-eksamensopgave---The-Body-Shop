"""Outbound W3C Web Push (RFC 8030 / RFC 8292 VAPID) network gateway.

Layer 3 (data) ONLY: encapsulates external HTTP push-endpoint I/O (`pywebpush`) so
Layer 2 (`bodyshift.business`) stays 100% free of network/HTTP client dependencies,
with zero upward imports from `bodyshift.business` or `bodyshift.presentation`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import pywebpush
from pywebpush import WebPushException


@dataclass(frozen=True, slots=True)
class WebPushDeliveryOutcome:
    """Pure data-layer outcome of an outbound W3C Web Push HTTP delivery attempt."""

    delivered: bool
    status_code: int | None = None
    response_text: str = ""
    unexpected_error: bool = False
    error_summary: str = ""


class WebPushSender(Protocol):
    """Callable gateway contract for outbound VAPID-authenticated W3C Web Push."""

    def __call__(
        self,
        *,
        endpoint: str,
        p256dh_key: str,
        auth_key: str,
        payload: str,
        vapid_private_key: str,
        vapid_subject: str,
        urgency: str = "normal",
        ttl: int = 3600,
        timeout: int = 10,
    ) -> WebPushDeliveryOutcome: ...


def _extract_webpush_status_code(exc: WebPushException) -> int | None:
    response = getattr(exc, "response", None)
    status_code = getattr(response, "status_code", None)
    return int(status_code) if isinstance(status_code, int) else None


def _extract_webpush_response_text(exc: WebPushException) -> str:
    response = getattr(exc, "response", None)
    text = getattr(response, "text", None)
    if isinstance(text, str) and text.strip():
        return text.strip()[:200]
    return ""


def send_vapid_web_push(
    *,
    endpoint: str,
    p256dh_key: str,
    auth_key: str,
    payload: str,
    vapid_private_key: str,
    vapid_subject: str,
    urgency: str = "normal",
    ttl: int = 3600,
    timeout: int = 10,
) -> WebPushDeliveryOutcome:
    """Send an encrypted W3C Web Push message over HTTPS to a browser push service."""
    try:
        pywebpush.webpush(
            subscription_info={
                "endpoint": endpoint,
                "keys": {
                    "p256dh": p256dh_key,
                    "auth": auth_key,
                },
            },
            data=payload,
            vapid_private_key=vapid_private_key,
            vapid_claims={"sub": vapid_subject},
            headers={"Urgency": urgency},
            ttl=ttl,
            timeout=timeout,
        )
        return WebPushDeliveryOutcome(delivered=True, status_code=201)
    except WebPushException as exc:
        return WebPushDeliveryOutcome(
            delivered=False,
            status_code=_extract_webpush_status_code(exc),
            response_text=_extract_webpush_response_text(exc),
            unexpected_error=False,
            error_summary=str(exc),
        )
    except Exception as exc:
        return WebPushDeliveryOutcome(
            delivered=False,
            status_code=None,
            response_text="",
            unexpected_error=True,
            error_summary=str(exc),
        )
