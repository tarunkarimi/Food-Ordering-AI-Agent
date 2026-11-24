"""Database-independent validation of current menu cart items."""

import pytest
from fastapi import HTTPException

from src.api.routes.cart import _authoritative_item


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
