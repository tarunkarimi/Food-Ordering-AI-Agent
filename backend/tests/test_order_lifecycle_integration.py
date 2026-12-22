"""End-to-end order lifecycle through the production LangGraph tool wiring.

The synthetic AI tool calls are the only model substitute. Every order request
uses a real HTTP connection to a temporary instance of the menu backend.
"""

import importlib.util
import json
import os
import socket
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import uvicorn
from sqlalchemy.engine import make_url
from sqlalchemy import text
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.graph import END, START, StateGraph

from src.agents.nodes.tool_node import tool_node
from src.agents.state import Cart, OrderState
from src.configs.config import config
from src.db.database import SessionLocal
from src.db.models import User
from sqlalchemy import delete
from tests.menu_server_support import (
    MenuBackendReadinessError,
    stop_menu_backend,
    wait_for_menu_backend,
)


def _load_menu_backend():
    main_path = (
        Path(__file__).resolve().parents[2]
        / "menu-backend"
        / "main.py"
    )
    menu_directory = str(main_path.parent)
    if menu_directory not in sys.path:
        sys.path.insert(0, menu_directory)

    spec = importlib.util.spec_from_file_location(
        "integration_menu_backend",
        main_path,
    )

    module = importlib.util.module_from_spec(spec)

    assert spec.loader is not None

    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    return module


def _available_port():
    with socket.socket(
        socket.AF_INET,
        socket.SOCK_STREAM,
    ) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def menu_backend(monkeypatch):
    if os.getenv("CI", "").casefold() != "true":
        pytest.fail("Order lifecycle persistence integration is CI-only.")
    menu_url = os.getenv("MENU_DATABASE_URL", "")
    test_url = os.getenv("TEST_DATABASE_URL", "")
    menu_test_name = os.getenv("MENU_TEST_DATABASE_NAME", "")
    if (
        not menu_test_name
        or menu_test_name != os.getenv("TEST_DATABASE_NAME")
        or os.getenv("MENU_TEST_DATABASE_CONFIRMATION")
        != f"I_ACKNOWLEDGE_TEST_DATABASE:{menu_test_name}"
    ):
        pytest.fail("The menu integration database requires its own matching CI test designation.")
    try:
        menu_target = make_url(menu_url)
        test_target = make_url(test_url)
    except Exception:
        pytest.fail("The menu integration database must match the designated CI database.")
    if (
        not menu_target.host
        or menu_target.get_backend_name() not in {"postgres", "postgresql"}
        or (menu_target.host, menu_target.port or 5432, menu_target.database)
        != (test_target.host, test_target.port or 5432, test_target.database)
        or test_target.database != os.getenv("TEST_DATABASE_NAME")
        or os.getenv("TEST_DATABASE_CONFIRMATION")
        != f"I_ACKNOWLEDGE_TEST_DATABASE:{os.getenv('TEST_DATABASE_NAME', '')}"
    ):
        pytest.fail("The menu integration database must match the designated CI test database.")
    menu = _load_menu_backend()
    # The in-process menu module reads its service key from the process
    # environment at import time, while backend settings load it from
    # backend/.env. Keep the credential private but align the two services for
    # this disposable integration server.
    menu.MENU_SERVICE_API_KEY = config.MENU_SERVICE_API_KEY

    # The lifecycle test intentionally uses a disposable database. Unlike the
    # unit-test menu mocks, that database has no application fixture catalog by
    # default, so seed only the minimal tenant consumed by this test. This is
    # test-harness data, not a production fallback or a protected database.
    from tests.test_authenticated_cart import MENU_ITEMS
    fixture_items = [
        *MENU_ITEMS,
        {
            "id": "item-003",
            "title": "Masala Dosa",
            "base_price": 100.0,
            "variations": [],
        },
    ]

    with menu.get_catalog_repository().engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO menu_backend.restaurants
                    (subdomain, name, listing_type, is_active, delivery_available,
                     accepting_orders, operational_status, verification_status)
                VALUES
                    ('test', 'Test Restaurant', 'local_fixture', true, true,
                     true, 'active', 'approved')
                ON CONFLICT (subdomain) DO UPDATE SET
                    name = EXCLUDED.name,
                    is_active = true,
                    delivery_available = true,
                    accepting_orders = true,
                    operational_status = 'active',
                    verification_status = 'approved'
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO menu_backend.restaurant_catalogs
                    (subdomain, restaurant_name, catalog_json)
                VALUES (:subdomain, :restaurant_name, CAST(:catalog_json AS jsonb))
                ON CONFLICT (subdomain) DO UPDATE SET
                    restaurant_name = EXCLUDED.restaurant_name,
                    catalog_json = EXCLUDED.catalog_json,
                    updated_at = now()
                """
            ),
            {
                "subdomain": "test",
                "restaurant_name": "Test Restaurant",
                "catalog_json": json.dumps({"items": fixture_items}),
            },
        )
        category_id = connection.execute(
            text(
                """
                INSERT INTO menu_backend.restaurant_categories
                    (restaurant_subdomain, name)
                VALUES ('test', 'Fixture')
                ON CONFLICT (restaurant_subdomain, name)
                DO UPDATE SET name = EXCLUDED.name
                RETURNING id
                """
            )
        ).scalar_one()
        connection.execute(
            text(
                """
                INSERT INTO menu_backend.menu_items
                    (id, restaurant_subdomain, category_id, title, price,
                     is_available, is_vegetarian, attributes)
                VALUES
                    ('item-001', 'test', :category_id, 'Chicken Biryani',
                     220, true, false, '{}'::jsonb)
                ON CONFLICT (id) DO UPDATE SET
                    restaurant_subdomain = EXCLUDED.restaurant_subdomain,
                    category_id = EXCLUDED.category_id,
                    title = EXCLUDED.title,
                    price = EXCLUDED.price,
                    is_available = true
                """
            ),
            {"category_id": category_id},
        )
        connection.execute(
            text(
                """
                INSERT INTO menu_backend.menu_items
                    (id, restaurant_subdomain, category_id, title, price,
                     is_available, is_vegetarian, attributes)
                VALUES
                    ('item-003', 'test', :category_id, 'Masala Dosa',
                     100, true, true, '{}'::jsonb)
                ON CONFLICT (id) DO UPDATE SET
                    restaurant_subdomain = EXCLUDED.restaurant_subdomain,
                    category_id = EXCLUDED.category_id,
                    title = EXCLUDED.title,
                    price = EXCLUDED.price,
                    is_available = true
                """
            ),
            {"category_id": category_id},
        )
        connection.execute(
            text(
                """
                INSERT INTO menu_backend.inventory_items
                    (restaurant_subdomain, item_id, track_inventory,
                     stock_quantity, low_stock_threshold)
                VALUES ('test', 'item-001', true, 100, 1)
                ON CONFLICT (restaurant_subdomain, item_id) DO UPDATE SET
                    track_inventory = true,
                    stock_quantity = GREATEST(menu_backend.inventory_items.stock_quantity, 100)
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO menu_backend.inventory_items
                    (restaurant_subdomain, item_id, track_inventory,
                     stock_quantity, low_stock_threshold)
                VALUES ('test', 'item-003', true, 100, 1)
                ON CONFLICT (restaurant_subdomain, item_id) DO UPDATE SET
                    track_inventory = true,
                    stock_quantity = GREATEST(menu_backend.inventory_items.stock_quantity, 100)
                """
            )
        )

    port = _available_port()

    server = uvicorn.Server(
        uvicorn.Config(
            menu.app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
        )
    )

    server_errors = []

    def run_server():
        try:
            server.run()
        except Exception as exc:  # Keep thread failures visible without leaking messages.
            server_errors.append(type(exc).__name__)

    thread = threading.Thread(
        target=run_server,
        daemon=True,
        name="menu-backend-integration-server",
    )
    base_url = f"http://127.0.0.1:{port}"
    # Patch the concrete tool module as well as the shared settings object.
    # This makes the harness explicit even if import order creates a second
    # settings reference during the in-process menu-module load.
    from src.agents.tools import cart as cart_tools
    monkeypatch.setattr(cart_tools.config, "MENU_BACKEND_URL", base_url)
    thread.start()

    try:
        try:
            wait_for_menu_backend(server, thread, base_url, server_errors)
        except MenuBackendReadinessError as exc:
            pytest.fail(
                str(exc)
            )

        monkeypatch.setattr(config, "MENU_BACKEND_URL", base_url)
        yield SimpleNamespace(url=base_url, module=menu)
    finally:
        if not stop_menu_backend(server, thread):
            pytest.fail("Menu backend integration server thread did not shut down cleanly.")


@pytest.fixture
def synthetic_order_user(menu_backend):
    from tests.test_authenticated_cart import signup_and_login

    user_id, _token = signup_and_login()
    yield user_id

    repository = menu_backend.module.get_order_repository()
    import order_storage
    with repository.sessions() as session, session.begin():
        session.execute(delete(order_storage.MenuOrder).where(
            order_storage.MenuOrder.user_id == str(user_id)
        ))
    repository.engine.dispose()
    with SessionLocal() as db:
        db.execute(delete(User).where(User.id == user_id))
        db.commit()


@pytest.fixture
def tool_graph():
    graph = StateGraph(OrderState)

    graph.add_node("tools", tool_node)
    graph.add_edge(START, "tools")
    graph.add_edge("tools", END)

    return graph.compile()


def invoke_tool(
    graph,
    state,
    name,
    args,
    tool_call_id,
):
    state = dict(state)

    state["messages"] = list(
        state.get("messages", [])
    ) + [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": name,
                    "args": args,
                    "id": tool_call_id,
                    "type": "tool_call",
                }
            ],
        )
    ]

    return graph.invoke(state)


def initial_state(user_id):
    return {
        "messages": [],
        "cart": Cart(items=[]),
        "orderId": None,
        "order_status": None,
        "order_confirmation_pending": False,
        "restaurant_name": "Test Restaurant",
        "subdomain": "test",
        # Tools require the authenticated graph owner before they inspect or
        # call the order backend. This synthetic identity is isolated to this
        # in-process integration test.
        "user_id": user_id,
        "delivery_address": {
            "recipient_name": "Synthetic Customer",
            "phone": "+919876543210",
            "house_building": "10 Test Road",
            "street_locality": "Synthetic Locality",
            "city": "Hyderabad",
            "state": "Telangana",
            "postal_code": "500001",
        },
        "finished": False,
    }


def prepare_and_confirm(graph, state, tool_call_id):
    """Exercise the real review tool before simulating an explicit yes."""
    state = invoke_tool(graph, state, "confirm_order", {}, f"{tool_call_id}-review")
    assert state["order_confirmation_pending"] is True
    assert state["delivery_address_review"]["delivery_address"]["phone"] == "+919876543210"
    state["messages"] = [HumanMessage(content="yes")]
    return state


def test_order_lifecycle_over_real_menu_backend(
    menu_backend,
    tool_graph,
    synthetic_order_user,
):
    state = initial_state(synthetic_order_user)

    # 1. The agent's registered add_cart tool builds the cart.
    # Chicken Biryani has variations, so the test explicitly selects Regular.
    state = invoke_tool(
        tool_graph,
        state,
        "add_cart",
        {
            "item_id": "item-001",
            "title": "Chicken Biryani",
            "new_item": {
                "key": "item-001|regular",
                "quantity": 2,
                "base_price": 220.0,
                "variation": {
                    "id": "regular",
                    "name": "Regular",
                    "price": "220",
                },
            },
        },
        "add-regular",
    )

    assert len(state["cart"].items) == 1
    assert state["cart"].items[0].units[0].quantity == 2
    assert state["cart"].items[0].units[0].variation is not None
    assert (
        state["cart"].items[0].units[0].variation.id
        == "regular"
    )

    # 2. The actual review tool validates current prices and delivery details.
    state = prepare_and_confirm(tool_graph, state, "first-order")

    # 3. place_order sends an actual POST to the running menu backend.
    state = invoke_tool(
        tool_graph,
        state,
        "place_order",
        {},
        "place-order",
    )

    order_id = state["orderId"]

    assert order_id
    assert order_id.startswith("ORD-")
    assert state["order_status"] == "confirmed"
    assert state["cart"].items == []
    assert state["finished"] is True
    assert (
        state["order_confirmation_pending"] is False
    )

    # 4. Status lookup fetches the same persisted order through an actual GET.
    state_before_status = dict(state)

    state = invoke_tool(
        tool_graph,
        state,
        "get_order_status",
        {},
        "confirmed-status",
    )

    assert (
        "is confirmed."
        in state["messages"][-1].content
    )
    assert (
        state["cart"]
        == state_before_status["cart"]
    )
    assert (
        state["orderId"]
        == state_before_status["orderId"]
    )
    assert (
        state["finished"]
        is state_before_status["finished"]
    )

    # 5. Cancellation sends an actual DELETE and changes only lifecycle status.
    state_before_cancel = dict(state)

    state = invoke_tool(
        tool_graph,
        state,
        "cancel_order",
        {},
        "cancel-order",
    )

    assert state["order_status"] == "cancelled"
    assert state["cart"] == state_before_cancel["cart"]
    assert state["orderId"] == order_id
    assert (
        state["finished"]
        is state_before_cancel["finished"]
    )

    # 6. The persisted order remains retrievable and reports cancelled status.
    state = invoke_tool(
        tool_graph,
        state,
        "get_order_status",
        {},
        "cancelled-status",
    )

    assert (
        "Order "
        + order_id
        + " is cancelled."
        in state["messages"][-1].content
    )
    assert (
        "Status: cancelled"
        in state["messages"][-1].content
    )

    # 7. A real backend 404 must not alter the existing lifecycle state.
    before_missing_cancel = dict(state)

    # The unknown-order ownership lookup normally consults persistence before
    # making an upstream request. Keep this in-process integration test
    # database-independent while exercising the real menu backend's 404 path.
    with (
        patch("src.agents.tools.order.SessionLocal"),
        patch(
            "src.agents.tools.order.begin_operation",
            return_value=SimpleNamespace(
                status="pending", attempts=1, id=1, response_json=None,
            ),
        ),
        patch("src.agents.tools.order.mark_operation_retryable"),
        patch(
            "src.agents.tools.order.get_order_history",
            return_value=SimpleNamespace(
                order_id="ORD-MISSING",
                restaurant_name="Test Restaurant",
                subdomain="test",
            ),
        ),
    ):
        state = invoke_tool(
            tool_graph,
            state,
            "cancel_order",
            {
                "order_id": "ORD-MISSING",
            },
            "missing-cancel",
        )

    assert isinstance(
        state["messages"][-1],
        ToolMessage,
    )
    assert (
        "was not found"
        in state["messages"][-1].content
    )
    assert (
        state["cart"]
        == before_missing_cancel["cart"]
    )
    assert (
        state["orderId"]
        == before_missing_cancel["orderId"]
    )
    assert (
        state["order_status"]
        == before_missing_cancel["order_status"]
    )
    assert (
        state["finished"]
        is before_missing_cancel["finished"]
    )


def test_new_order_can_be_placed_after_completed_order(
    menu_backend,
    tool_graph,
    synthetic_order_user,
):
    state = initial_state(synthetic_order_user)

    # First order.
    state = invoke_tool(
        tool_graph,
        state,
        "add_cart",
        {
            "item_id": "item-001",
            "title": "Chicken Biryani",
            "new_item": {
                "key": "item-001|large",
                "quantity": 1,
                "base_price": 280.0,
                "variation": {
                    "id": "large",
                    "name": "Large",
                    "price": "280",
                },
            },
        },
        "first-add",
    )

    state["delivery_address"] = initial_state(synthetic_order_user)["delivery_address"]
    state = prepare_and_confirm(tool_graph, state, "second-order")

    state = invoke_tool(
        tool_graph,
        state,
        "place_order",
        {},
        "first-place",
    )

    first_order_id = state["orderId"]

    assert first_order_id
    assert state["finished"] is True
    assert state["cart"].items == []

    # Starting a new cart must reopen the active-order lifecycle.
    state = invoke_tool(
        tool_graph,
        state,
        "add_cart",
        {
            "item_id": "item-003",
            "title": "Masala Dosa",
            "new_item": {
                "key": "item-003|no_variant",
                "quantity": 1,
                "base_price": 100.0,
            },
        },
        "second-add",
    )

    assert state["finished"] is False
    assert len(state["cart"].items) == 1
    assert (
        state["cart"].items[0].item_id
        == "item-003"
    )

    # Confirm and place the second order.
    state["delivery_address"] = initial_state(synthetic_order_user)["delivery_address"]
    state = prepare_and_confirm(tool_graph, state, "third-order")

    state = invoke_tool(
        tool_graph,
        state,
        "place_order",
        {},
        "second-place",
    )

    second_order_id = state["orderId"]

    assert second_order_id
    assert second_order_id != first_order_id
    assert state["order_status"] == "confirmed"
    assert state["cart"].items == []
    assert state["finished"] is True
    assert (
        state["order_confirmation_pending"] is False
    )
