"""Focused Batch 12 contracts for grocery substitution boundaries."""

import pytest
from pydantic import ValidationError

from src.api.routes.cart import CartCheckoutRequest
from src.api.routes.operations import SubstitutionDecisionRequest, SubstitutionProposalRequest
from src.api.schemas.delivery_address import DeliveryAddress


def address() -> dict[str, str | None]:
    return {
        "recipient_name": "Test Customer",
        "phone": "9876543210",
        "house_building": "1 Test House",
        "street_locality": "Test Road",
        "landmark": None,
        "city": "Hyderabad",
        "state": "Telangana",
        "postal_code": "500814",
        "delivery_instructions": None,
    }


@pytest.mark.parametrize("preference", ["allow", "ask_customer", "reject"])
def test_checkout_schema_accepts_documented_substitution_preferences(preference: str):
    request = CartCheckoutRequest(confirm=True, delivery_address=DeliveryAddress(**address()), substitution_preference=preference)
    assert request.substitution_preference == preference


def test_checkout_schema_defaults_to_customer_confirmation():
    request = CartCheckoutRequest(confirm=True, delivery_address=DeliveryAddress(**address()))
    assert request.substitution_preference == "ask_customer"


def test_checkout_schema_rejects_unknown_substitution_preference():
    with pytest.raises(ValidationError):
        CartCheckoutRequest(confirm=True, delivery_address=DeliveryAddress(**address()), substitution_preference="anything")


def test_authenticated_substitution_payloads_are_strict_and_validated():
    proposal = SubstitutionProposalRequest(substitute_item_id="store-pear", quantity=2, note="Out of stock")
    decision = SubstitutionDecisionRequest(approved=True, note="Approved")
    assert proposal.quantity == 2
    assert decision.approved is True
    with pytest.raises(ValidationError):
        SubstitutionProposalRequest(substitute_item_id="", quantity=0, unexpected=True)
