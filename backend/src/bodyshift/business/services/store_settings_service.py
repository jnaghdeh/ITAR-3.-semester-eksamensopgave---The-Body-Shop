"""Store configuration service: opening hours, shift types, supplements, and VAPID keys.

Layer 2 (business) ONLY: zero FastAPI, Pydantic, or psycopg imports.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import logging
from collections.abc import Sequence
from decimal import Decimal
from typing import Any
from urllib.parse import urlparse

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from bodyshift.business.exceptions import (
    BodyShiftError,
    DatabaseUnavailableError,
    ValidationError,
)
from bodyshift.business.models import ShiftType, StoreOpeningHour, StoreSettingsSnapshot
from bodyshift.data.db import CheckViolationError, DataError, DataUnavailableError
from bodyshift.data.records import (
    ShiftTypeRecord,
    StoreOpeningHourRecord,
    StoreSettingsRecord,
)
from bodyshift.data.uow import UnitOfWorkFactory

_UNSET: Any = object()

logger = logging.getLogger(__name__)

DEFAULT_VAPID_SUBJECT = "mailto:drift@bodyshift.dk"
_DISALLOWED_VAPID_TLDS = frozenset({"local", "localhost", "invalid", "internal"})


def normalize_vapid_subject(raw: str | None) -> str:
    """Ensure VAPID `sub` is a valid public-TLD `mailto:` or `https://` URI for APNs/FCM.

    Apple Web Push (`web.push.apple.com`) and Google FCM reject `.local` domains in
    `mailto:` VAPID claims with `400 BadJwtToken`. Any non-routable or malformed subject
    falls back cleanly to `mailto:drift@bodyshift.dk`.
    """
    subject = (raw or "").strip()
    if subject.startswith("mailto:"):
        addr = subject.removeprefix("mailto:").strip()
        if "@" in addr and not any(ch.isspace() for ch in addr):
            local_part, _, host = addr.partition("@")
            host_lower = host.lower().rstrip(".")
            if local_part and "." in host_lower:
                tld = host_lower.rsplit(".", 1)[-1]
                if len(tld) >= 2 and tld not in _DISALLOWED_VAPID_TLDS:
                    return f"mailto:{local_part}@{host_lower}"
    elif subject.startswith("https://"):
        parsed = urlparse(subject)
        host_lower = (parsed.hostname or "").lower().rstrip(".")
        if host_lower and "." in host_lower:
            tld = host_lower.rsplit(".", 1)[-1]
            if len(tld) >= 2 and tld not in _DISALLOWED_VAPID_TLDS:
                return subject

    logger.warning(
        "VAPID_SUBJECT %r is not accepted by mobile push services (APNs/FCM); falling back to %s",
        raw,
        DEFAULT_VAPID_SUBJECT,
    )
    return DEFAULT_VAPID_SUBJECT

MAX_SUPPLEMENT_DKK = Decimal("999999.99")
MAX_WEEKLY_WAGE_BUDGET_DKK = Decimal("99999999.99")
_P256_ORDER = int(
    "FFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551",
    16,
)


def _decode_base64url(raw: str, *, label: str) -> bytes:
    cleaned = raw.strip()
    if not cleaned:
        raise ValidationError(f"{label} må ikke være tom.")
    if any(ch.isspace() for ch in cleaned):
        raise ValidationError(f"{label} indeholder ugyldige blanktegn.")
    padded = cleaned + "=" * ((4 - len(cleaned) % 4) % 4)
    try:
        return base64.urlsafe_b64decode(padded.encode("ascii"))
    except (UnicodeEncodeError, ValueError, binascii.Error) as exc:
        raise ValidationError(f"{label} er ikke gyldig base64url.") from exc


def validate_vapid_keypair(public_key_b64: str, private_key_b64: str) -> tuple[str, str]:
    """Validate an RFC 8292 ECDSA P-256 VAPID keypair and verify public/private match.

    Returns normalized unpadded base64url `(public_key, private_key)` or raises
    `ValidationError` if either key is malformed, wrong curve/length, or mismatched.
    """
    pub_bytes = _decode_base64url(public_key_b64, label="VAPID_PUBLIC_KEY")
    priv_bytes = _decode_base64url(private_key_b64, label="VAPID_PRIVATE_KEY")

    if len(pub_bytes) != 65 or pub_bytes[0] != 0x04:
        raise ValidationError(
            "VAPID_PUBLIC_KEY skal være et 65-byte ukomprimeret ECDSA P-256 punkt."
        )
    if len(priv_bytes) != 32:
        raise ValidationError("VAPID_PRIVATE_KEY skal være en 32-byte ECDSA P-256 nøgle.")

    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pub_bytes)
    except ValueError as exc:
        raise ValidationError("VAPID_PUBLIC_KEY er ikke et gyldigt P-256 punkt.") from exc

    private_int = int.from_bytes(priv_bytes, "big")
    if private_int <= 0 or private_int >= _P256_ORDER:
        raise ValidationError("VAPID_PRIVATE_KEY er uden for gyldigt P-256 interval.")

    try:
        derived_priv = ec.derive_private_key(private_int, ec.SECP256R1())
    except ValueError as exc:
        raise ValidationError("VAPID_PRIVATE_KEY kunne ikke indlæses som P-256 nøgle.") from exc

    derived_pub_bytes = derived_priv.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    if not hmac.compare_digest(derived_pub_bytes, pub_bytes):
        raise ValidationError(
            "VAPID_PUBLIC_KEY og VAPID_PRIVATE_KEY stemmer ikke overens som nøglepar."
        )

    norm_pub = base64.urlsafe_b64encode(pub_bytes).rstrip(b"=").decode("ascii")
    norm_priv = base64.urlsafe_b64encode(priv_bytes).rstrip(b"=").decode("ascii")
    return norm_pub, norm_priv


def generate_vapid_keypair() -> tuple[str, str]:
    """Generate an RFC 8292 ECDSA P-256 VAPID keypair encoded as unpadded base64url."""
    private_key = ec.generate_private_key(ec.SECP256R1())
    private_bytes = private_key.private_numbers().private_value.to_bytes(32, "big")
    public_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    public_b64 = base64.urlsafe_b64encode(public_bytes).rstrip(b"=").decode("ascii")
    private_b64 = base64.urlsafe_b64encode(private_bytes).rstrip(b"=").decode("ascii")
    return public_b64, private_b64


def _validate_dkk_amount(amount: Decimal, *, label: str, max_value: Decimal) -> None:
    if not amount.is_finite():
        raise ValidationError(f"{label} skal være et gyldigt endeligt beløb.")
    if amount < Decimal("0"):
        raise ValidationError(f"{label} må ikke være negativt.")
    if amount > max_value:
        raise ValidationError(f"{label} må højst være {max_value} DKK.")


def _to_opening_hour(record: StoreOpeningHourRecord) -> StoreOpeningHour:
    return StoreOpeningHour(
        weekday=record.weekday,
        is_open=record.is_open,
        opens_at=record.opens_at,
        closes_at=record.closes_at,
        closed_on_public_holidays=record.closed_on_public_holidays,
    )


def _to_shift_type(record: ShiftTypeRecord) -> ShiftType:
    return ShiftType(
        id=record.id,
        code=record.code,
        name_da=record.name_da,
        color_hex=record.color_hex,
        sort_order=record.sort_order,
    )


def _to_snapshot(
    settings: StoreSettingsRecord,
    opening_hours: Sequence[StoreOpeningHourRecord],
    shift_types: Sequence[ShiftTypeRecord],
) -> StoreSettingsSnapshot:
    return StoreSettingsSnapshot(
        store_name=settings.store_name,
        timezone=settings.timezone,
        supplement_evening_dkk=settings.supplement_evening_dkk,
        supplement_saturday_dkk=settings.supplement_saturday_dkk,
        supplement_sunday_holiday_dkk=settings.supplement_sunday_holiday_dkk,
        weekly_wage_budget_dkk=settings.weekly_wage_budget_dkk,
        opening_hours=tuple(_to_opening_hour(item) for item in opening_hours),
        shift_types=tuple(_to_shift_type(item) for item in shift_types),
    )


class StoreSettingsService:
    """Reads and updates store opening hours, supplement rates, wage budget, and VAPID keys."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        vapid_public_key: str = "",
        vapid_private_key: str = "",
        vapid_subject: str = DEFAULT_VAPID_SUBJECT,
    ) -> None:
        self._uow_factory = uow_factory
        self._env_vapid_public_key = vapid_public_key.strip()
        self._env_vapid_private_key = vapid_private_key.strip()
        self._vapid_subject = normalize_vapid_subject(vapid_subject)

    @property
    def vapid_subject(self) -> str:
        return self._vapid_subject

    def ensure_vapid_keys(self) -> tuple[str, str]:
        """Return validated VAPID keys, or atomically generate and persist an ephemeral pair."""
        has_env_pub = bool(self._env_vapid_public_key)
        has_env_priv = bool(self._env_vapid_private_key)
        if has_env_pub != has_env_priv:
            raise ValidationError(
                "Både VAPID_PUBLIC_KEY og VAPID_PRIVATE_KEY skal konfigureres sammen "
                "(eller begge efterlades tomme)."
            )
        if has_env_pub and has_env_priv:
            return validate_vapid_keypair(
                self._env_vapid_public_key,
                self._env_vapid_private_key,
            )

        try:
            with self._uow_factory() as uow:
                existing = uow.store_settings.get_settings()
                if existing is not None:
                    db_pub = (existing.vapid_public_key or "").strip()
                    db_priv = (existing.vapid_private_key or "").strip()
                    if bool(db_pub) != bool(db_priv):
                        raise ValidationError(
                            "Gemte VAPID-nøgler i databasen er ufuldstændige."
                        )
                    if db_pub and db_priv:
                        return validate_vapid_keypair(db_pub, db_priv)

                public_key, private_key = generate_vapid_keypair()
                saved = uow.store_settings.save_vapid_keys_if_missing(public_key, private_key)
                saved_pub = (saved.vapid_public_key or "").strip()
                saved_priv = (saved.vapid_private_key or "").strip()
                if not saved_pub or not saved_priv:
                    raise ValidationError("Kunne ikke gemme gyldige VAPID-nøgler.")
                return validate_vapid_keypair(saved_pub, saved_priv)
        except ValidationError:
            raise
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def get_vapid_public_key(self) -> str:
        """Return the active VAPID public key for browser PushManager subscription."""
        public_key, _private_key = self.ensure_vapid_keys()
        return public_key

    def get_store_settings(self) -> StoreSettingsSnapshot:
        """Return the current store settings, opening hours, and shift types."""
        try:
            with self._uow_factory() as uow:
                settings = uow.store_settings.get_settings()
                if settings is None:
                    settings = uow.store_settings.update_settings()
                opening_hours = uow.store_settings.get_opening_hours()
                shift_types = uow.store_settings.list_shift_types()
                return _to_snapshot(settings, opening_hours, shift_types)
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc

    def update_store_settings(
        self,
        *,
        store_name: str | None = None,
        supplement_evening_dkk: Decimal | None = None,
        supplement_saturday_dkk: Decimal | None = None,
        supplement_sunday_holiday_dkk: Decimal | None = None,
        weekly_wage_budget_dkk: Decimal | None = _UNSET,
        opening_hours: Sequence[StoreOpeningHour] | None = None,
    ) -> StoreSettingsSnapshot:
        """Validate and persist updates to store configuration and opening hours."""
        cleaned_store_name: str | None = None
        if store_name is not None:
            cleaned_store_name = store_name.strip()
            if len(cleaned_store_name) < 2:
                raise ValidationError("Butiksnavn skal indeholde mindst 2 tegn.")

        for label, amount in (
            ("Aftentillæg", supplement_evening_dkk),
            ("Lørdagstillæg", supplement_saturday_dkk),
            ("Søn- og helligdagstillæg", supplement_sunday_holiday_dkk),
        ):
            if amount is not None:
                _validate_dkk_amount(amount, label=label, max_value=MAX_SUPPLEMENT_DKK)

        if weekly_wage_budget_dkk is not _UNSET and weekly_wage_budget_dkk is not None:
            _validate_dkk_amount(
                weekly_wage_budget_dkk,
                label="Ugentligt lønbudget",
                max_value=MAX_WEEKLY_WAGE_BUDGET_DKK,
            )

        hour_records: list[StoreOpeningHourRecord] | None = None
        if opening_hours is not None:
            seen_weekdays: set[int] = set()
            hour_records = []
            for item in opening_hours:
                if item.weekday < 0 or item.weekday > 6:
                    raise ValidationError("Ugedag skal være mellem 0 (mandag) og 6 (søndag).")
                if item.weekday in seen_weekdays:
                    raise ValidationError("Hver ugedag må kun angives én gang i åbningstiderne.")
                if item.closes_at <= item.opens_at:
                    raise ValidationError("Lukketid skal være efter åbningstid.")
                seen_weekdays.add(item.weekday)
                hour_records.append(
                    StoreOpeningHourRecord(
                        weekday=item.weekday,
                        is_open=item.is_open,
                        opens_at=item.opens_at,
                        closes_at=item.closes_at,
                        closed_on_public_holidays=item.closed_on_public_holidays,
                    )
                )

        try:
            with self._uow_factory() as uow:
                update_kwargs: dict[str, Any] = {}
                if cleaned_store_name is not None:
                    update_kwargs["store_name"] = cleaned_store_name
                if supplement_evening_dkk is not None:
                    update_kwargs["supplement_evening_dkk"] = supplement_evening_dkk
                if supplement_saturday_dkk is not None:
                    update_kwargs["supplement_saturday_dkk"] = supplement_saturday_dkk
                if supplement_sunday_holiday_dkk is not None:
                    update_kwargs["supplement_sunday_holiday_dkk"] = supplement_sunday_holiday_dkk
                if weekly_wage_budget_dkk is not _UNSET:
                    update_kwargs["weekly_wage_budget_dkk"] = weekly_wage_budget_dkk

                if update_kwargs:
                    settings = uow.store_settings.update_settings(**update_kwargs)
                else:
                    settings = uow.store_settings.get_settings()
                    if settings is None:
                        settings = uow.store_settings.update_settings()

                if hour_records is not None:
                    persisted_hours = uow.store_settings.update_opening_hours(hour_records)
                else:
                    persisted_hours = uow.store_settings.get_opening_hours()

                shift_types = uow.store_settings.list_shift_types()
                return _to_snapshot(settings, persisted_hours, shift_types)
        except CheckViolationError as exc:
            raise ValidationError("De angivne butiksindstillinger er ugyldige.") from exc
        except DataUnavailableError as exc:
            raise DatabaseUnavailableError() from exc
        except DataError as exc:
            raise BodyShiftError() from exc
