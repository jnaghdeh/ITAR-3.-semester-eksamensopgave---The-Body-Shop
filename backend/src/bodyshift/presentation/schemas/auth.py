"""Pydantic v2 DTOs for /api/v1/auth/* matching contracts/openapi.yaml (T028).

Layer 1 (presentation) ONLY: zero imports from bodyshift.data.
Enforces FR-002 password policy (min 8 non-whitespace chars and distinct from current_password).
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from bodyshift.presentation.schemas.employees import EmployeeManagerDetail

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class LoginRequest(BaseModel):
    """Request payload for POST /api/v1/auth/login (US-02)."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(json_schema_extra={"format": "email"})
    password: str = Field(min_length=1)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not _EMAIL_RE.match(cleaned) or len(cleaned) > 254:
            raise ValueError("Indtast venligst en gyldig arbejds-e-mailadresse.")
        return cleaned


class ChangePasswordRequest(BaseModel):
    """Request payload for POST /api/v1/auth/change-password (FR-002)."""

    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1)
    new_password: str = Field(
        min_length=8,
        description=(
            "Must be at least 8 non-whitespace characters and distinct from "
            "current_password (FR-002)."
        ),
    )

    @field_validator("new_password")
    @classmethod
    def _validate_new_password_complexity(cls, value: str) -> str:
        non_ws_count = sum(1 for ch in value if not ch.isspace())
        if non_ws_count < 8:
            raise ValueError(
                "Den nye adgangskode skal indeholde mindst 8 tegn ud over mellemrum."
            )
        return value

    @model_validator(mode="after")
    def _validate_distinct_from_current(self) -> ChangePasswordRequest:
        if self.new_password == self.current_password:
            raise ValueError(
                "Den nye adgangskode skal være forskellig fra din nuværende adgangskode."
            )
        return self


class CurrentUserResponse(EmployeeManagerDetail):
    """Authenticated user's own profile returned by /auth/login, /auth/me, and password change."""
