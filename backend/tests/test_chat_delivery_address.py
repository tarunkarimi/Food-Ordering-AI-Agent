from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_current_session
from src.api.routes import chats
from src.main import app
from src.services.chat_agent import ChatAgentService


client = TestClient(app)


def _auth():
    return SimpleNamespace(user=SimpleNamespace(id=71))


@pytest.fixture
def authenticated_client():
    app.dependency_overrides[get_current_session] = _auth
    yield client
    app.dependency_overrides.pop(get_current_session, None)


def _request(address):
    return {
        "session_id": "synthetic-session",
        "restaurant_name": "Synthetic Restaurant",
        "subdomain": "synthetic",
        "address": address,
    }


def test_chat_address_partial_update_retains_missing_fields_and_never_adds_chat_message(
    authenticated_client, monkeypatch
):
    state = {
        "restaurant_name": "Synthetic Restaurant",
        "subdomain": "synthetic",
        "delivery_address_draft": {"recipient_name": "Synthetic Customer"},
    }
    monkeypatch.setattr(chats, "_prepare_delivery_state", lambda **_kwargs: state)
    update = Mock()
    monkeypatch.setattr(chats.chat_agent_service, "update_state", update)

    response = authenticated_client.patch(
        "/api/chats/delivery-address",
        json=_request({"city": "Hyderabad"}),
    )

    assert response.status_code == 200
    result = response.json()
    assert result["complete"] is False
    assert result["draft"]["recipient_name"] == "Synthetic Customer"
    assert result["draft"]["city"] == "Hyderabad"
    assert "phone" in result["missing_fields"]
    saved = update.call_args.args[1]
    assert saved["delivery_address_collection_pending"] is True
    assert "messages" not in saved
    assert update.call_args.args[0]["configurable"]["thread_id"] == "user:71:session:synthetic-session"


def test_chat_address_completion_normalizes_phone_and_clears_review(
    authenticated_client, monkeypatch
):
    monkeypatch.setattr(chats, "_prepare_delivery_state", lambda **_kwargs: {})
    update = Mock()
    monkeypatch.setattr(chats.chat_agent_service, "update_state", update)
    address = {
        "recipient_name": "Synthetic Customer",
        "phone": "9876543210",
        "house_building": "10 Test Road",
        "street_locality": "Synthetic Locality",
        "city": "Hyderabad",
        "state": "Telangana",
        "postal_code": "500001",
    }

    response = authenticated_client.patch(
        "/api/chats/delivery-address",
        json=_request(address),
    )

    assert response.status_code == 200
    result = response.json()
    assert result["complete"] is True
    assert result["draft"]["phone"] == "+919876543210"
    saved = update.call_args.args[1]
    assert saved["delivery_address"] == result["draft"]
    assert saved["delivery_address_review"] is None
    assert saved["order_confirmation_pending"] is False


def test_cancel_chat_checkout_clears_pending_address_and_review(
    authenticated_client, monkeypatch
):
    update = Mock()
    monkeypatch.setattr(chats.chat_agent_service, "update_state", update)

    response = authenticated_client.post(
        "/api/chats/checkout/cancel",
        json={
            "session_id": "synthetic-session",
            "restaurant_name": "Synthetic Restaurant",
            "subdomain": "synthetic",
        },
    )

    assert response.status_code == 200
    assert response.json()["cancelled"] is True
    saved = update.call_args.args[1]
    assert saved["delivery_address"] is None
    assert saved["delivery_address_draft"] == {}
    assert saved["delivery_address_collection_pending"] is False
    assert saved["delivery_address_review"] is None
    assert saved["order_confirmation_pending"] is False


def test_chat_address_validation_does_not_echo_invalid_values(
    authenticated_client, monkeypatch
):
    monkeypatch.setattr(chats, "_prepare_delivery_state", lambda **_kwargs: {})
    response = authenticated_client.patch(
        "/api/chats/delivery-address",
        json=_request({"phone": "not-a-real-number", "postal_code": "000000"}),
    )
    assert response.status_code == 422
    assert "not-a-real-number" not in response.text
    assert "000000" not in response.text
    assert set(response.json()["detail"]["invalid_fields"]) == {"phone", "postal_code"}


def test_chat_address_cannot_change_during_checkout_reconciliation(
    authenticated_client, monkeypatch
):
    monkeypatch.setattr(
        chats,
        "_prepare_delivery_state",
        lambda **_kwargs: {"delivery_address_checkout_fingerprint": "fingerprint"},
    )
    update = Mock()
    monkeypatch.setattr(chats.chat_agent_service, "update_state", update)
    response = authenticated_client.patch(
        "/api/chats/delivery-address",
        json=_request({"city": "Hyderabad"}),
    )
    assert response.status_code == 409
    update.assert_not_called()


def test_address_like_chat_text_is_not_stored_or_sent_to_the_model(
    authenticated_client, monkeypatch
):
    monkeypatch.setattr(chats, "_prepare_delivery_state", lambda **_kwargs: {})
    update = Mock()
    stream = Mock()
    monkeypatch.setattr(chats.chat_agent_service, "update_state", update)
    monkeypatch.setattr(chats.chat_agent_service, "stream_response", stream)
    response = authenticated_client.post(
        "/api/chats/orders",
        json={
            "session_id": "synthetic-session",
            "restaurant_name": "Synthetic Restaurant",
            "subdomain": "synthetic",
            "user_message": "Deliver to 12 Test Road, 98765 43210, PIN 500001",
        },
    )
    assert response.status_code == 200
    assert "98765" not in response.text
    assert "500001" not in response.text
    assert '"type": "delivery_address_request"' in response.text
    stream.assert_not_called()
    assert update.call_args.args[1]["delivery_address_collection_pending"] is True


def test_abandoned_chat_address_is_cleared_after_ttl(monkeypatch):
    class FakeAgent:
        def __init__(self):
            self.values = {}

        def update_state(self, _config, values):
            self.values.update(values)

        def get_state(self, _config):
            return SimpleNamespace(values=self.values)

    class FakeTimer:
        def __init__(self, _delay, function, args):
            self.function = function
            self.args = args

        def start(self):
            pass

        def cancel(self):
            pass

    monkeypatch.setattr("src.services.chat_agent.threading.Timer", FakeTimer)
    agent = FakeAgent()
    service = ChatAgentService(agent=agent)
    config = {"configurable": {"thread_id": "user:71:session:synthetic-session"}}
    timestamp = "2026-01-01T00:00:00+00:00"
    service.update_state(config, {
        "delivery_address_draft": {"city": "Synthetic City"},
        "delivery_address_updated_at": timestamp,
    })
    timer = service._address_expiry_timers[config["configurable"]["thread_id"]][1]
    timer.function(*timer.args)
    assert agent.values["delivery_address_draft"] == {}
    assert agent.values["delivery_address_updated_at"] is None


def test_pending_checkout_address_is_retained_for_reconciliation(monkeypatch):
    class FakeAgent:
        def __init__(self):
            self.values = {"delivery_address_checkout_fingerprint": "pending"}

        def get_state(self, _config):
            return SimpleNamespace(values=self.values)

        def update_state(self, _config, values):
            self.values.update(values)

    class FakeTimer:
        def __init__(self, _delay, function, args):
            self.function = function
            self.args = args

        def start(self):
            pass

        def cancel(self):
            pass

    monkeypatch.setattr("src.services.chat_agent.threading.Timer", FakeTimer)
    agent = FakeAgent()
    service = ChatAgentService(agent=agent)
    config = {"configurable": {"thread_id": "user:71:session:synthetic-session"}}
    service.update_state(config, {
        "delivery_address": {"city": "Synthetic City"},
        "delivery_address_updated_at": "2026-01-01T00:00:00+00:00",
    })
    timer = service._address_expiry_timers[config["configurable"]["thread_id"]][1]
    timer.function(*timer.args)
    assert agent.values["delivery_address"]["city"] == "Synthetic City"
