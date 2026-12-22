import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.api.dependencies import AuthenticatedSession, get_current_session
from src.db.base import Base
from src.db.database import get_db
from src.db.models import (
    DeliveryAssignment,
    DeliveryAssignmentEvent,
    DeliveryLocation,
    DeliveryPartnerProfile,
    DeliveryPartnerZone,
    DeliveryProof,
    DeliveryZone,
    OrderHistory,
    OrderLifecycleEvent,
    User,
    UserRoleAssignment,
)
from src.main import app
from src.services.order_history import create_order_history


@pytest.fixture
def api_context():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    seed_db = factory()

    def override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)
    yield seed_db, client
    app.dependency_overrides.pop(get_current_session, None)
    app.dependency_overrides.pop(get_db, None)
    seed_db.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def user(db, label):
    row = User(email=f"{label}-{uuid4().hex}@example.test", password_hash="synthetic")
    db.add(row)
    db.flush()
    return row


def sign_in(client, row):
    app.dependency_overrides[get_current_session] = lambda: AuthenticatedSession(
        user=row, session=SimpleNamespace(id="batch12-session")
    )


def role(db, user_id, name, *, active=True):
    db.add(UserRoleAssignment(user_id=user_id, role=name, is_active=active))


def profile(db, row, *, status="approved", online=True):
    role(db, row.id, "delivery_partner")
    db.add(DeliveryPartnerProfile(user_id=row.id, status=status, is_online=online))


def order(db, customer, order_id=None, *, postal_code="500001", status="ready_for_pickup"):
    return create_order_history(
        db,
        user_id=customer.id,
        order_id=order_id or f"B12-{uuid4().hex}",
        restaurant_name="Batch 12 Test Restaurant",
        subdomain="test-shop",
        status=status,
        subtotal=Decimal("100.00"),
        total_items=1,
        items=[{"item_id": "meal", "title": "Meal", "quantity": 1, "base_price": 100}],
        delivery_address={"postal_code": postal_code, "line1": "Test Street"},
        final_total=Decimal("100.00"),
    )


def test_zone_management_assignment_removal_and_eligibility(api_context):
    db, client = api_context
    admin = user(db, "admin")
    customer = user(db, "customer")
    partner = user(db, "partner")
    role(db, admin.id, "administrator")
    profile(db, partner)
    target = order(db, customer)
    db.commit()

    sign_in(client, admin)
    created = client.post(
        "/api/operations/admin/delivery/zones",
        json={"name": "Hyderabad Central", "postal_codes": ["500001", "500002"], "is_active": True},
    )
    assert created.status_code == 201
    zone_id = created.json()["id"]
    assert client.post(f"/api/operations/admin/delivery/partners/{partner.id}/zones/{zone_id}").status_code == 201
    assert client.get(f"/api/operations/admin/delivery/partners/{partner.id}/zones").json()["zone_ids"] == [zone_id]

    sign_in(client, partner)
    claimed = client.post(f"/api/operations/delivery/orders/{target.order_id}/claim", headers={"Idempotency-Key": "claim-zone-1"})
    assert claimed.status_code == 200
    assert claimed.json()["order"]["status"] == "assigned_to_delivery"

    sign_in(client, admin)
    assert client.delete(f"/api/operations/admin/delivery/partners/{partner.id}/zones/{zone_id}").status_code == 204
    updated = client.patch(f"/api/operations/admin/delivery/zones/{zone_id}", json={"name": "Hyderabad Central", "postal_codes": ["500001"], "is_active": False})
    assert updated.status_code == 200 and updated.json()["is_active"] is False


def test_rejection_reassignment_suspension_and_no_eligible_partner(api_context):
    db, client = api_context
    admin = user(db, "admin-reassign")
    customer = user(db, "customer-reassign")
    first = user(db, "first-partner")
    second = user(db, "second-partner")
    role(db, admin.id, "administrator")
    profile(db, first)
    profile(db, second)
    zone = DeliveryZone(name="North", postal_codes=json.dumps(["500001"]), is_active=True)
    db.add(zone)
    db.flush()
    db.add_all([DeliveryPartnerZone(delivery_partner_user_id=first.id, zone_id=zone.id), DeliveryPartnerZone(delivery_partner_user_id=second.id, zone_id=zone.id)])
    target = order(db, customer)
    db.commit()

    sign_in(client, first)
    assert client.post(f"/api/operations/delivery/orders/{target.order_id}/claim", headers={"Idempotency-Key": "reject-claim"}).status_code == 200
    sign_in(client, second)
    assert client.post(f"/api/operations/delivery/orders/{target.order_id}/claim", headers={"Idempotency-Key": "wrong-claim"}).status_code == 409

    sign_in(client, first)
    rejected = client.post(f"/api/operations/delivery/orders/{target.order_id}/reject", headers={"Idempotency-Key": "reject-1"})
    assert rejected.status_code == 200 and rejected.json()["assigned_partner"] == second.id
    replay = client.post(f"/api/operations/delivery/orders/{target.order_id}/reject", headers={"Idempotency-Key": "reject-1"})
    assert replay.status_code == 200 and replay.json()["replayed"] is True

    sign_in(client, admin)
    suspended = client.post(f"/api/operations/admin/delivery/partners/{second.id}/verify", json={"approved": False, "note": "Suspended for test"})
    assert suspended.status_code == 200 and suspended.json()["status"] == "deactivated"
    db.expire_all()
    assignment = db.scalar(select(DeliveryAssignment).where(DeliveryAssignment.order_id == target.order_id))
    assert assignment.delivery_partner_user_id == first.id

    db.query(DeliveryPartnerZone).delete()
    db.commit()
    none = client.post(f"/api/operations/admin/delivery/orders/{target.order_id}/reassign", headers={"Idempotency-Key": "admin-reassign-1"})
    assert none.status_code == 200 and none.json()["reassigned"] is False


def test_customer_scoped_tracking_location_otp_and_partner_authorization(api_context):
    db, client = api_context
    customer = user(db, "tracking-customer")
    other_customer = user(db, "other-customer")
    partner = user(db, "tracking-partner")
    other_partner = user(db, "other-partner")
    profile(db, partner)
    profile(db, other_partner)
    target = order(db, customer, status="out_for_delivery")
    other_order = order(db, other_customer, status="out_for_delivery")
    db.add_all([
        DeliveryAssignment(user_id=customer.id, order_id=target.order_id, delivery_partner_user_id=partner.id, status="out_for_delivery"),
        DeliveryAssignment(user_id=other_customer.id, order_id=other_order.order_id, delivery_partner_user_id=other_partner.id, status="out_for_delivery"),
        DeliveryLocation(order_id=target.order_id, delivery_partner_user_id=partner.id, latitude=17.385044, longitude=78.486671),
    ])
    otp = "123456"
    db.add(DeliveryProof(order_id=target.order_id, otp_hash=hashlib.sha256(otp.encode()).hexdigest(), expires_at=datetime.now(timezone.utc) + timedelta(minutes=10)))
    db.commit()

    sign_in(client, customer)
    tracking = client.get(f"/api/operations/orders/{target.order_id}/delivery-tracking")
    assert tracking.status_code == 200 and tracking.json()["location"]["latitude"] == 17.385044
    assert tracking.json()["history"]
    assert client.get(f"/api/operations/orders/{other_order.order_id}/delivery-tracking").status_code == 404

    sign_in(client, other_partner)
    assert client.post(f"/api/operations/delivery/orders/{target.order_id}/location", json={"latitude": 1, "longitude": 1}).status_code == 403
    assert client.post(f"/api/operations/orders/{target.order_id}/delivery-proof/otp").status_code == 403
    sign_in(client, partner)
    assert client.post(f"/api/operations/delivery/orders/{target.order_id}/location", json={"latitude": 17.4, "longitude": 78.5}).status_code == 200
    requested = client.post(f"/api/operations/orders/{target.order_id}/delivery-proof/otp")
    assert requested.status_code == 200
    otp = requested.json()["otp"]
    assert len(otp) == 6 and otp.isdigit()
    proof = db.scalar(select(DeliveryProof).where(DeliveryProof.order_id == target.order_id))
    assert proof.otp_hash == hashlib.sha256(otp.encode()).hexdigest()
    completed = client.post(f"/api/operations/delivery/orders/{target.order_id}/complete", headers={"Idempotency-Key": "otp-complete-1"}, json={"otp": otp})
    assert completed.status_code == 200 and completed.json()["order"]["status"] == "delivered"
    replay = client.post(f"/api/operations/delivery/orders/{target.order_id}/complete", headers={"Idempotency-Key": "otp-complete-1"}, json={"otp": otp})
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    db.expire_all()
    assert db.scalar(select(DeliveryProof).where(DeliveryProof.order_id == target.order_id)).verified_at is not None


def test_duplicate_claim_is_idempotent_and_assignment_history_is_consistent(api_context):
    db, client = api_context
    customer = user(db, "duplicate-customer")
    partner = user(db, "duplicate-partner")
    other = user(db, "duplicate-other")
    profile(db, partner)
    profile(db, other)
    target = order(db, customer)
    db.commit()

    sign_in(client, partner)
    first = client.post(f"/api/operations/delivery/orders/{target.order_id}/claim", headers={"Idempotency-Key": "same-claim"})
    replay = client.post(f"/api/operations/delivery/orders/{target.order_id}/claim", headers={"Idempotency-Key": "same-claim"})
    assert first.status_code == replay.status_code == 200
    assert replay.json()["replayed"] is True
    sign_in(client, other)
    blocked = client.post(f"/api/operations/delivery/orders/{target.order_id}/claim", headers={"Idempotency-Key": "other-claim"})
    assert blocked.status_code == 409
    assert db.query(DeliveryAssignment).filter(DeliveryAssignment.order_id == target.order_id).count() == 1
    events = db.scalars(select(DeliveryAssignmentEvent).where(DeliveryAssignmentEvent.order_id == target.order_id)).all()
    lifecycle = db.scalars(select(OrderLifecycleEvent).where(OrderLifecycleEvent.order_id == target.order_id)).all()
    assert len(events) == 1 and events[0].action == "claimed"
    assert [item.to_status for item in lifecycle][-1] == "assigned_to_delivery"


def test_failed_delivery_is_audited_and_admin_recovery_persists_reassignment(api_context):
    db, client = api_context
    admin = user(db, "failed-admin")
    customer = user(db, "failed-customer")
    reporting_partner = user(db, "failed-reporter")
    replacement_partner = user(db, "failed-replacement")
    role(db, admin.id, "administrator")
    profile(db, reporting_partner)
    profile(db, replacement_partner)
    target = order(db, customer, status="out_for_delivery")
    db.add(DeliveryAssignment(
        user_id=customer.id, order_id=target.order_id,
        delivery_partner_user_id=reporting_partner.id, status="out_for_delivery",
    ))
    db.commit()

    sign_in(client, reporting_partner)
    failed = client.post(
        f"/api/operations/delivery/orders/{target.order_id}/fail",
        headers={"Idempotency-Key": "failure-reason-1"},
        json={"reason": "customer_unavailable", "note": "No answer at door"},
    )
    assert failed.status_code == 200
    assert failed.json()["order"]["status"] == "failed_delivery"
    event = db.scalar(select(OrderLifecycleEvent).where(
        OrderLifecycleEvent.order_id == target.order_id,
        OrderLifecycleEvent.to_status == "failed_delivery",
    ))
    assert "failure_reason:customer_unavailable" in event.note
    assert "No answer at door" in event.note

    sign_in(client, admin)
    recovered = client.post(
        f"/api/operations/admin/delivery/orders/{target.order_id}/reassign",
        headers={"Idempotency-Key": "recover-failed-1"},
        json={"reason": "customer_contacted"},
    )
    assert recovered.status_code == 200
    assert recovered.json()["reassigned"] is True
    db.expire_all()
    persisted_order = db.scalar(select(OrderHistory).where(OrderHistory.order_id == target.order_id))
    persisted_assignment = db.scalar(select(DeliveryAssignment).where(DeliveryAssignment.order_id == target.order_id))
    assert persisted_order.status == "assigned_to_delivery"
    assert persisted_assignment.delivery_partner_user_id == replacement_partner.id
