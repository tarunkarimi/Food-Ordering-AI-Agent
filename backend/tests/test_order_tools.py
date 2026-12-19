from unittest.mock import Mock, patch

import requests
from langchain_core.messages import HumanMessage
import pytest

from tests.test_cart_tools import make_cart, make_state, run_tool
from src.services.order_operations import fingerprint


ADDRESS = {
    "recipient_name": "Synthetic Customer",
    "phone": "+919876543210",
    "house_building": "10 Test Road",
    "street_locality": "Synthetic Locality",
    "city": "Hyderabad",
    "state": "Telangana",
    "postal_code": "500001",
}


@pytest.fixture(autouse=True)
def current_menu(monkeypatch):
    monkeypatch.setattr(
        "src.agents.tools.cart._fetch_menu_items_for_tenant",
        lambda _subdomain: ([{
            "id": "item-001",
            "title": "Chicken Biryani",
            "base_price": 220.0,
            "variations": [],
        }], None),
    )


def confirmed_state():
    state = make_state(make_cart())
    state["user_id"] = 123
    state["order_confirmation_pending"] = True
    state["delivery_address"] = ADDRESS
    state["messages"] = [HumanMessage(content="yes")]
    state["delivery_address_review_fingerprint"] = fingerprint({
        "restaurant_name": "Test Restaurant",
        "subdomain": "test",
        "user_id": "123",
        "items": [{
            "item_id": "item-001",
            "title": "Chicken Biryani",
            "quantity": 2,
            "base_price": 220.0,
            "variation": None,
        }],
        "delivery_address": ADDRESS | {"landmark": None, "delivery_instructions": None},
    })
    return state


def place(state):
    return run_tool(
        state,
        "place_order",
        {},
        "test-place-order",
    )


def response(status_code=201, payload=None):
    result = Mock()
    result.status_code = status_code
    result.json.return_value = payload or {
        "order_id": "ORD-123",
        "subtotal": 440.0,
        "status": "confirmed",
    }
    result.raise_for_status.side_effect = (
        requests.HTTPError(f"{status_code} error")
        if status_code >= 400
        else None
    )
    return result


def test_place_order_requires_confirmation_pending_state():
    state = make_state(make_cart())
    state["order_confirmation_pending"] = False
    state["messages"] = [HumanMessage(content="yes")]

    with patch(
        "src.agents.tools.cart.requests.post"
    ) as post:
        result = place(state)

    post.assert_not_called()

    assert len(result["cart"].items) == 1
    assert result["orderId"] is None
    assert result["finished"] is False
    assert result["order_confirmation_pending"] is False


def test_place_order_rejects_non_affirmative_latest_confirmation():
    state = confirmed_state()
    state["messages"] = [
        HumanMessage(content="yes"),
        HumanMessage(content="no"),
    ]

    with patch(
        "src.agents.tools.cart.requests.post"
    ) as post:
        result = place(state)

    post.assert_not_called()

    assert len(result["cart"].items) == 1
    assert result["orderId"] is None
    assert result["finished"] is False
    assert result["order_confirmation_pending"] is True


def test_place_order_accepts_explicit_confirm_order_response():
    state = confirmed_state()
    state["messages"] = [
        HumanMessage(content="confirm order")
    ]

    with patch(
        "src.agents.tools.cart._place_order_with_outbox",
        return_value=(response().json.return_value, 2),
    ) as place_order:
        result = place(state)

    place_order.assert_called_once()

    assert result["orderId"] == "ORD-123"
    assert result["finished"] is True
    assert result["order_confirmation_pending"] is False


def test_place_order_does_not_use_stale_affirmative_confirmation():
    state = confirmed_state()
    state["messages"] = [
        HumanMessage(content="yes"),
        HumanMessage(content="Actually, wait"),
    ]

    with patch(
        "src.agents.tools.cart.requests.post"
    ) as post:
        result = place(state)

    post.assert_not_called()

    assert len(result["cart"].items) == 1
    assert result["orderId"] is None
    assert result["finished"] is False
    assert result["order_confirmation_pending"] is True


def test_empty_cart_cannot_place_order():
    state = confirmed_state()
    state["cart"].items = []

    with patch(
        "src.agents.tools.cart.requests.post"
    ) as post:
        result = place(state)

    post.assert_not_called()

    assert result["cart"].items == []
    assert result["orderId"] is None
    assert result["finished"] is False


def test_successful_order_placement_clears_cart_and_sets_completion():
    state = confirmed_state()

    with patch(
        "src.agents.tools.cart._place_order_with_outbox",
        return_value=(response().json.return_value, 2),
    ) as place_order:
        result = place(state)

    place_order.assert_called_once()

    assert result["cart"].items == []
    assert result["orderId"] == "ORD-123"
    assert result["order_status"] == "confirmed"
    assert result["finished"] is True
    assert result["order_confirmation_pending"] is False


def test_backend_errors_preserve_order_state():
    for status_code in (400, 500):
        state = confirmed_state()

        with patch(
            "src.agents.tools.cart._place_order_with_outbox",
            side_effect=requests.HTTPError(f"synthetic {status_code}"),
        ):
            result = place(state)

        assert len(result["cart"].items) == 1
        assert result["orderId"] is None
        assert result["finished"] is False
        assert result["order_confirmation_pending"] is True


def test_connection_failure_preserves_order_state():
    state = confirmed_state()

    with patch(
        "src.agents.tools.cart._place_order_with_outbox",
        side_effect=requests.ConnectionError,
    ):
        result = place(state)

    assert len(result["cart"].items) == 1
    assert result["orderId"] is None
    assert result["finished"] is False
    assert result["order_confirmation_pending"] is True


def test_timeout_preserves_order_state():
    state = confirmed_state()

    with patch(
        "src.agents.tools.cart._place_order_with_outbox",
        side_effect=requests.Timeout,
    ):
        result = place(state)

    assert len(result["cart"].items) == 1
    assert result["orderId"] is None
    assert result["finished"] is False
    assert result["order_confirmation_pending"] is True


def test_missing_order_id_preserves_order_state():
    state = confirmed_state()

    with patch(
        "src.agents.tools.cart._place_order_with_outbox",
        side_effect=ValueError("synthetic malformed upstream result"),
    ):
        result = place(state)

    assert len(result["cart"].items) == 1
    assert result["orderId"] is None
    assert result["finished"] is False
    assert result["order_confirmation_pending"] is True
