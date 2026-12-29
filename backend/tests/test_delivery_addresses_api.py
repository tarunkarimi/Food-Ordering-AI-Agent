"""Saved addresses and postal serviceability API coverage."""

from fastapi.testclient import TestClient

from src.db.database import SessionLocal
from src.db.models import DeliveryZone
from src.main import app
from tests.test_authenticated_cart import auth_headers, signup_and_login

client = TestClient(app)

SAMPLE_ADDRESS = {
    "recipient_name": "Tarun Test",
    "phone": "9876543210",
    "house_building": "12A",
    "street_locality": "Banjara Hills",
    "landmark": None,
    "city": "Hyderabad",
    "state": "Telangana",
    "postal_code": "500034",
    "delivery_instructions": None,
}


def test_saved_addresses_are_owned_and_serviceability_is_honest():
    user_a, token_a = signup_and_login()
    _, token_b = signup_and_login()

    unauth = client.get("/api/addresses")
    assert unauth.status_code == 401

    created = client.post(
        "/api/addresses",
        headers=auth_headers(token_a),
        json={"label": "Home", "is_default": True, "address": SAMPLE_ADDRESS},
    )
    assert created.status_code == 201
    address_id = created.json()["address"]["id"]
    assert created.json()["address"]["phone"].startswith("+91")
    assert created.json()["address"]["is_default"] is True

    listed = client.get("/api/addresses", headers=auth_headers(token_a))
    assert listed.status_code == 200
    assert len(listed.json()["addresses"]) == 1

    foreign = client.patch(
        f"/api/addresses/{address_id}",
        headers=auth_headers(token_b),
        json={"label": "Stolen"},
    )
    assert foreign.status_code == 404

    other_list = client.get("/api/addresses", headers=auth_headers(token_b))
    assert other_list.json()["addresses"] == []

    serviceability = client.get(
        "/api/addresses/serviceability",
        headers=auth_headers(token_a),
        params={"postal_code": "500034"},
    )
    assert serviceability.status_code == 200
    body = serviceability.json()
    assert body["postal_code"] == "500034"
    assert "zones_configured" in body
    assert "message" in body
    if not body["zones_configured"]:
        assert body["serviceable"] is None

    with SessionLocal() as db:
        zone = DeliveryZone(
            name=f"Batch19 Zone {user_a}",
            postal_codes='["500034"]',
            is_active=True,
        )
        db.add(zone)
        db.commit()

    covered = client.get(
        "/api/addresses/serviceability",
        headers=auth_headers(token_a),
        params={"postal_code": "500034"},
    )
    assert covered.status_code == 200
    assert covered.json()["zones_configured"] is True
    assert covered.json()["serviceable"] is True

    outside = client.get(
        "/api/addresses/serviceability",
        headers=auth_headers(token_a),
        params={"postal_code": "560001"},
    )
    assert outside.status_code == 200
    assert outside.json()["serviceable"] is False

    deleted = client.delete(
        f"/api/addresses/{address_id}",
        headers=auth_headers(token_a),
    )
    assert deleted.status_code == 204
    assert client.get("/api/addresses", headers=auth_headers(token_a)).json()["addresses"] == []


def test_address_label_collision_and_limit_rules():
    _, token = signup_and_login()
    first = client.post(
        "/api/addresses",
        headers=auth_headers(token),
        json={"label": "Office", "address": SAMPLE_ADDRESS},
    )
    assert first.status_code == 201
    duplicate = client.post(
        "/api/addresses",
        headers=auth_headers(token),
        json={"label": "Office", "address": {**SAMPLE_ADDRESS, "postal_code": "500001"}},
    )
    assert duplicate.status_code == 422
