"""Database-independent validation of current menu cart items."""

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from src.api.routes.cart import (
    CartItemRequest,
    _authoritative_item,
)
from src.api.routes.chats import ManualCartItemRequest, ManualCartRequest
from src.agents.tools.cart import MAX_CART_LINE_QUANTITY, _valid_quantity


@pytest.mark.parametrize(
    "item",
    [
        {"id": "item-1", "title": "Soup", "base_price": 5, "available": False},
        {"id": "item-1", "title": "Soup", "base_price": 5, "is_available": "false"},
        {"id": "item-1", "title": "Soup", "base_price": 5, "status": "unknown"},
    ],
)
def test_cart_rejects_unavailable_or_unverifiable_menu_items(item):
    with pytest.raises(HTTPException) as raised:
        _authoritative_item(
            item,
            item_id="item-1",
            title="Soup",
            quantity=1,
            variation_id=None,
        )

    assert raised.value.status_code == 409


def test_cart_accepts_current_catalog_items_without_optional_availability_flag():
    authoritative = _authoritative_item(
        {"id": "item-1", "title": "Soup", "base_price": 5},
        item_id="item-1",
        title="Soup",
        quantity=1,
        variation_id=None,
    )

    assert authoritative["unit_price"] == 5


@pytest.mark.parametrize("quantity", [0, -1, 1.5, True, 100])
def test_cart_quantity_rejects_invalid_values(quantity):
    assert not _valid_quantity(quantity)
    with pytest.raises(ValidationError):
        CartItemRequest.model_validate(
            {
                "restaurant_name": "Test Restaurant",
                "subdomain": "test",
                "item_id": "item-1",
                "title": "Soup",
                "quantity": quantity,
            }
        )
    with pytest.raises(ValidationError):
        ManualCartRequest.model_validate(
            {
                "session_id": "test-session",
                "restaurant_name": "Test Restaurant",
                "subdomain": "test",
                "quantity": quantity,
            }
        )


def test_maximum_cart_quantity_is_valid_for_direct_and_chat_adds():
    assert _valid_quantity(MAX_CART_LINE_QUANTITY)
    assert CartItemRequest.model_validate(
        {
            "restaurant_name": "Test Restaurant",
            "subdomain": "test",
            "item_id": "item-1",
            "title": "Soup",
            "quantity": MAX_CART_LINE_QUANTITY,
        }
    ).quantity == MAX_CART_LINE_QUANTITY


def test_legacy_cart_line_can_be_removed_above_new_add_limit():
    request = ManualCartItemRequest.model_validate(
        {"session_id": "test-session", "quantity": 120}
    )
    assert request.quantity == 120
