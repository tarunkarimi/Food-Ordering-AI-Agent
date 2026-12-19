"""Validated, normalized order-time delivery address snapshot."""

import re

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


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


class DeliveryAddressDraft(BaseModel):
    """Partial chat-form updates, validated with the checkout field rules."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    recipient_name: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    house_building: str | None = Field(default=None, max_length=100)
    street_locality: str | None = Field(default=None, max_length=200)
    landmark: str | None = Field(default=None, max_length=150)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=6)
    delivery_instructions: str | None = Field(default=None, max_length=500)

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        compact = re.sub(r"[\s()-]", "", value)
        digits = compact[3:] if compact.startswith("+91") else compact[2:] if compact.startswith("91") and len(compact) == 12 else compact
        if not re.fullmatch(r"[6-9]\d{9}", digits):
            raise ValueError("Enter a valid Indian mobile number.")
        return f"+91{digits}"

    @field_validator("postal_code")
    @classmethod
    def validate_postal_code(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"[1-9]\d{5}", value):
            raise ValueError("Enter a valid 6-digit Indian PIN code.")
        return value

    @field_validator("landmark", "delivery_instructions")
    @classmethod
    def normalize_optional(cls, value: str | None) -> str | None:
        return value or None


DELIVERY_ADDRESS_LABELS = {
    "recipient_name": "recipient name",
    "phone": "mobile number",
    "house_building": "house or building",
    "street_locality": "street or locality",
    "city": "city",
    "state": "state",
    "postal_code": "PIN code",
}


def merge_delivery_address_draft(
    existing: dict | None,
    update: dict,
) -> tuple[dict, list[str]]:
    """Merge a validated partial update and return any still-required keys."""

    current = DeliveryAddressDraft.model_validate(existing or {}).model_dump(
        exclude_none=True
    )
    incoming = DeliveryAddressDraft.model_validate(update).model_dump(
        exclude_unset=True,
        exclude_none=True,
    )
    merged = current | incoming
    missing = [
        name for name in DELIVERY_ADDRESS_LABELS
        if not isinstance(merged.get(name), str) or not merged[name].strip()
    ]
    if not missing:
        try:
            normalized = DeliveryAddress.model_validate(merged).model_dump(mode="json")
            return normalized, []
        except ValidationError:
            # Per-field draft validation normally catches this. Keep the form
            # in collection mode if persisted state was malformed.
            missing = list(DELIVERY_ADDRESS_LABELS)
    return merged, missing
