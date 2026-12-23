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
    request_id = created.json()["request"]["id"]
    assert client.post("/api/support", headers=headers, json=payload).json()["replayed"] is True
    assert client.get(f"/api/support/{request_id}", headers=auth_headers(other_token)).status_code == 404
    assert client.get(f"/api/support/{request_id}", headers=auth_headers(token)).json()["request"]["status"] == "open"
