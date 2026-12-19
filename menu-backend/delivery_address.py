"""Server-side validation for order delivery-address snapshots."""

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DeliveryAddress(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    recipient_name: str = Field(min_length=1, max_length=100)
    phone: str = Field(min_length=10, max_length=20)
    house_building: str = Field(min_length=1, max_length=100)
    street_locality: str = Field(min_length=1, max_length=200)
    landmark: str | None = Field(default=None, max_length=150)
    city: str = Field(min_length=1, max_length=100)
    state: str = Field(min_length=1, max_length=100)
    postal_code: str = Field(min_length=6, max_length=6)
    delivery_instructions: str | None = Field(default=None, max_length=500)

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value: str) -> str:
        compact = re.sub(r"[\s()\-]", "", value)
        digits = compact[3:] if compact.startswith("+91") else compact[2:] if compact.startswith("91") and len(compact) == 12 else compact
        if not re.fullmatch(r"[6-9]\d{9}", digits):
            raise ValueError("Enter a valid Indian mobile number.")
        return f"+91{digits}"

    @field_validator("postal_code")
    @classmethod
    def validate_postal_code(cls, value: str) -> str:
        if not re.fullmatch(r"[1-9]\d{5}", value):
            raise ValueError("Enter a valid 6-digit Indian PIN code.")
        return value

    @field_validator("landmark", "delivery_instructions")
    @classmethod
    def normalize_optional(cls, value: str | None) -> str | None:
        return value or None
