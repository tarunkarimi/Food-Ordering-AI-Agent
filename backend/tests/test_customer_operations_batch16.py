import json
from uuid import uuid4

from fastapi.testclient import TestClient

from src.db.database import SessionLocal
from src.db.models import CustomerNotification, NotificationDelivery, NotificationPreference
from src.main import app
from src.services.notifications import dispatch_notification_outbox, queue_order_notification
from tests.test_authenticated_cart import auth_headers, signup_and_login

client = TestClient(app)


def test_notification_events_are_deduplicated_and_delivery_retries_without_external_sends():
    user_id, token = signup_and_login()
    with SessionLocal() as db:
        preference = NotificationPreference(user_id=user_id, email_enabled=True)
        db.add(preference)
        db.flush()
        first = queue_order_notification(db, user_id=user_id, order_id="NOTIFY-001", event_type="delivered", event_key="delivery:NOTIFY-001:delivered")
        replay = queue_order_notification(db, user_id=user_id, order_id="NOTIFY-001", event_type="delivered", event_key="delivery:NOTIFY-001:delivered")
        assert first.id == replay.id
        db.commit()
        assert db.query(CustomerNotification).filter_by(user_id=user_id).count() == 1
        delivery = db.query(NotificationDelivery).filter_by(notification_id=first.id).one()

        def reject_provider(_channel, _user, _notification):
            from src.services.notifications import NotificationDeliveryError
            raise NotificationDeliveryError("synthetic_provider_failure")

        # Provider exceptions are mapped to retryable delivery failures; no real provider is called.
        try:
            dispatch_notification_outbox(db, sender=reject_provider)
        except Exception:
            raise
        db.refresh(delivery)
        assert delivery.status == "pending"
        assert delivery.attempts == 1
        assert delivery.last_error == "synthetic_provider_failure"


def test_notification_preferences_and_read_state_are_customer_scoped():
    _, token = signup_and_login()
    _, other_token = signup_and_login()
    headers = auth_headers(token)
    changed = client.put("/api/notifications/preferences", headers=headers, json={
        "in_app_enabled": False, "email_enabled": False, "sms_enabled": False,
    })
    assert changed.status_code == 200
    assert changed.json()["preferences"]["in_app_enabled"] is False
    with SessionLocal() as db:
        user_id = int(client.get("/api/auth/me", headers=headers).json()["id"])
        row = queue_order_notification(db, user_id=user_id, order_id="NOTIFY-002", event_type="order_placed", event_key=f"test:{uuid4()}", critical=True)
        db.commit()
        row_id = row.id
    assert client.get("/api/notifications", headers=headers).json()["notifications"]
    assert client.post(f"/api/notifications/{row_id}/read", headers=auth_headers(other_token)).status_code == 404
    assert client.post(f"/api/notifications/{row_id}/read", headers=headers).json()["notification"]["is_read"] is True


def test_support_requests_are_private_idempotent_and_audited():
    _, token = signup_and_login()
    _, other_token = signup_and_login()
    headers = {**auth_headers(token), "Idempotency-Key": f"support-{uuid4()}"}
    payload = {"category": "other", "subject": "Account assistance", "description": "Please help with an account question."}
    created = client.post("/api/support", headers=headers, json=payload)
    assert created.status_code == 201
    body = created.json()["request"]
    request_id = body["id"]
    assert body["status"] == "open"
    assert body["status_label"] == "Submitted"
    assert client.post("/api/support", headers=headers, json=payload).json()["replayed"] is True
    assert client.get(f"/api/support/{request_id}", headers=auth_headers(other_token)).status_code == 404
    detail = client.get(f"/api/support/{request_id}", headers=auth_headers(token)).json()["request"]
    assert detail["status"] == "open"
    assert detail["history"][0]["action"] == "created"
    assert detail["history"][0]["note"] == "Support request submitted."
    notifications = client.get("/api/notifications", headers=auth_headers(token)).json()["notifications"]
    assert any(item["event_type"] == "support_created" and item["event_key"] == f"support:{request_id}:created" for item in notifications)


def test_support_rejects_whitespace_blank_fields_and_foreign_orders():
    _, token = signup_and_login()
    headers = auth_headers(token)
    blank_subject = client.post(
        "/api/support",
        headers={**headers, "Idempotency-Key": f"support-ws-{uuid4()}"},
        json={"category": "other", "subject": "    ", "description": "Description long enough for validation rules."},
    )
    assert blank_subject.status_code == 422
    blank_description = client.post(
        "/api/support",
        headers={**headers, "Idempotency-Key": f"support-desc-{uuid4()}"},
        json={"category": "other", "subject": "Need help please", "description": "\n\t  "},
    )
    assert blank_description.status_code == 422
    blank_order = client.post(
        "/api/support",
        headers={**headers, "Idempotency-Key": f"support-order-blank-{uuid4()}"},
        json={
            "order_id": "   ",
            "category": "delivery",
            "subject": "Delivery never arrived",
            "description": "Partner marked delivered but food never reached the door.",
        },
    )
    assert blank_order.status_code == 201
    assert blank_order.json()["request"]["order_id"] is None
    missing = client.post(
        "/api/support",
        headers={**headers, "Idempotency-Key": f"support-missing-{uuid4()}"},
        json={
            "order_id": "ORD-DOES-NOT-EXIST",
            "category": "product_quality",
            "subject": "Missing item report",
            "description": "An item was missing from my delivered order tonight.",
        },
    )
    assert missing.status_code == 404


def test_support_admin_status_transitions_and_internal_notes_stay_private():
    from src.db.models import UserRoleAssignment

    _, customer_token = signup_and_login()
    admin_id, admin_token = signup_and_login()
    with SessionLocal() as db:
        db.add(UserRoleAssignment(user_id=admin_id, role="administrator", is_active=True))
        db.commit()
    created = client.post(
        "/api/support",
        headers={**auth_headers(customer_token), "Idempotency-Key": f"support-admin-{uuid4()}"},
        json={
            "category": "product_quality",
            "subject": "Missing dosa from order",
            "description": "The bag arrived without the dosa that was charged on the receipt.",
        },
    )
    assert created.status_code == 201
    request_id = created.json()["request"]["id"]
    forbidden = client.patch(
        f"/api/support/admin/{request_id}",
        headers=auth_headers(customer_token),
        json={"status": "in_review", "resolution_notes": "Looking into this now."},
    )
    assert forbidden.status_code == 403
    reviewed = client.patch(
        f"/api/support/admin/{request_id}",
        headers=auth_headers(admin_token),
        json={
            "status": "in_review",
            "resolution_notes": "We are checking with the restaurant.",
            "internal_note": "Restaurant partner phone call scheduled.",
        },
    )
    assert reviewed.status_code == 200
    admin_payload = reviewed.json()["request"]
    assert admin_payload["status"] == "in_review"
    assert any(event["action"] == "internal_note" for event in admin_payload["history"])
    customer_detail = client.get(f"/api/support/{request_id}", headers=auth_headers(customer_token)).json()["request"]
    assert customer_detail["resolution_notes"] == "We are checking with the restaurant."
    assert all(event["action"] != "internal_note" for event in customer_detail["history"])
    invalid = client.patch(
        f"/api/support/admin/{request_id}",
        headers=auth_headers(admin_token),
        json={"status": "closed", "resolution_notes": "Closing without resolve first."},
    )
    assert invalid.status_code == 422
    resolved = client.patch(
        f"/api/support/admin/{request_id}",
        headers=auth_headers(admin_token),
        json={"status": "resolved", "resolution_notes": "Refund credit issued for the missing dosa."},
    )
    assert resolved.status_code == 200
    assert resolved.json()["request"]["status_label"] == "Resolved"
    closed = client.patch(
        f"/api/support/admin/{request_id}",
        headers=auth_headers(admin_token),
        json={"status": "closed", "resolution_notes": "Ticket closed after customer confirmation."},
    )
    assert closed.status_code == 200
    assert closed.json()["request"]["status"] == "closed"
    closed_again = client.patch(
        f"/api/support/admin/{request_id}",
        headers=auth_headers(admin_token),
        json={"status": "resolved", "resolution_notes": "Should not reopen via resolve."},
    )
    assert closed_again.status_code == 422
    note_on_closed = client.patch(
        f"/api/support/admin/{request_id}",
        headers=auth_headers(admin_token),
        json={"internal_note": "Follow-up call logged after closure."},
    )
    assert note_on_closed.status_code == 200
    assert note_on_closed.json()["request"]["status"] == "closed"
    assert any(
        event["action"] == "internal_note" and "Follow-up call" in (event.get("note") or "")
        for event in note_on_closed.json()["request"]["history"]
    )
    customer_after_close = client.get(
        f"/api/support/{request_id}", headers=auth_headers(customer_token)
    ).json()["request"]
    assert customer_after_close["status"] == "closed"
    assert all(event["action"] != "internal_note" for event in customer_after_close["history"])
    assert "Follow-up call" not in json.dumps(customer_after_close)
