"""PostgreSQL-only order persistence, ownership, and idempotency regressions.

This module is registered only in the isolated PostgreSQL CI job. Do not run
it against a local or application database.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import ipaddress
import os
import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text
from sqlalchemy.engine import make_url

from catalog_storage import PostgresCatalogRepository, get_catalog_repository
from main import app, get_order_repository
from order_storage import (
    IdempotencyConflict,
    MenuOrder,
    MenuOrderItem,
    MenuOrderLifecycleEvent,
    OrderStorageUnavailable,
    PostgresOrderRepository,
    request_fingerprint,
)
from financial_storage import FinancialLedgerEntry, FinancialSettlement, FinancialSettlementItem, PaymentAttempt, PaymentRefund, PaymentWebhookEvent


@pytest.fixture
def order_context():
    if os.getenv("CI", "").casefold() != "true":
        pytest.fail("PostgreSQL order integration tests are CI-only.")
    expected_name = os.getenv("MENU_TEST_DATABASE_NAME", "")
    if (
        not expected_name
        or os.getenv("MENU_TEST_DATABASE_CONFIRMATION")
        != f"I_ACKNOWLEDGE_TEST_DATABASE:{expected_name}"
        or not any(segment in expected_name.casefold().replace("-", "_").split("_") for segment in ("test", "ci", "e2e"))
    ):
        pytest.fail("A matching explicit menu test-database designation is required.")
    if re.search(r"(?:^|[_-])(prod|production|live)(?:[_-]|$)", expected_name, re.IGNORECASE):
        pytest.fail("Production or live database names cannot be used for integration tests.")
    target = os.getenv("MENU_DATABASE_URL", "")
    try:
        parsed = make_url(target)
    except Exception:
        pytest.fail("A valid explicitly designated menu test database is required.")
    try:
        is_loopback = parsed.host.casefold() == "localhost" or ipaddress.ip_address(parsed.host).is_loopback
    except ValueError:
        is_loopback = False
    if (
        parsed.get_backend_name() not in {"postgres", "postgresql"}
        or not parsed.host
        or parsed.database != expected_name
        or not is_loopback
    ):
        pytest.fail("Menu integration tests may only use a local designated CI PostgreSQL database.")
    migration_target = os.getenv("MENU_MIGRATION_DATABASE_URL", "")
    if migration_target:
        try:
            migration = make_url(migration_target)
            same_target = (
                migration.host.casefold(), migration.port or 5432, migration.database
            ) == (parsed.host.casefold(), parsed.port or 5432, parsed.database)
        except Exception:
            same_target = False
        if not same_target:
            pytest.fail("Menu migrations and integration tests must use the same designated CI database.")
    user_id = f"phase21-{uuid4().hex}"
    repository = PostgresOrderRepository()
    yield repository, user_id
    with repository.sessions() as session, session.begin():
        order_ids = select(MenuOrder.id).where(MenuOrder.user_id == user_id)
        attempt_ids = select(PaymentAttempt.id).where(PaymentAttempt.order_id.in_(order_ids))
        session.execute(delete(FinancialSettlementItem).where(FinancialSettlementItem.ledger_entry_id.in_(select(FinancialLedgerEntry.id).where(FinancialLedgerEntry.order_id.in_(order_ids)))))
        session.execute(FinancialLedgerEntry.__table__.update().where(FinancialLedgerEntry.order_id.in_(order_ids)).values(settlement_id=None))
        session.execute(delete(FinancialSettlement).where(FinancialSettlement.idempotency_key.like(f"test-settlement:{user_id}:%")))
        session.execute(delete(FinancialLedgerEntry).where(FinancialLedgerEntry.order_id.in_(order_ids)))
        session.execute(delete(PaymentRefund).where(PaymentRefund.order_id.in_(order_ids)))
        session.execute(delete(PaymentWebhookEvent).where(PaymentWebhookEvent.provider_event_id.like(f"test-event:{user_id}:%")))
        session.execute(delete(PaymentAttempt).where(PaymentAttempt.id.in_(attempt_ids)))
        session.execute(delete(MenuOrder).where(MenuOrder.user_id == user_id))
    repository.engine.dispose()


def payload(user_id: str, *, quantity: int = 2, subdomain: str = "test"):
    request = {
        "user_id": user_id,
        "subdomain": subdomain,
        "restaurant_name": "Test Restaurant",
        "delivery_address": {
            "recipient_name": "Synthetic E2E Recipient", "phone": "+919876543210",
            "house_building": "12 Test House", "street_locality": "Example Road",
            "landmark": None, "city": "Hyderabad", "state": "Telangana",
            "postal_code": "500001", "delivery_instructions": "Synthetic instruction",
        },
        "items": [{
            "item_id": "synthetic-item-1",
            "title": "Synthetic Item",
            "quantity": quantity,
            "base_price": 12.5,
            "variation": None,
        }],
        "subtotal": quantity * 12.5,
    }
    return {
        **request,
        "idempotency_key": "phase21-key-" + user_id[-12:],
        "request_fingerprint": request_fingerprint(request),
    }


def online_payload(user_id: str):
    request = payload(user_id)
    request["payment_method"] = "online"
    request["request_fingerprint"] = request_fingerprint({key: value for key, value in request.items() if key not in {"idempotency_key", "request_fingerprint"}})
    return request


def test_online_payment_capture_webhook_replay_refund_and_settlement(order_context, monkeypatch):
    from payment_provider import TestPaymentProvider
    from payment_service import add_delivery_earning, create_payment_attempt, create_refund, create_settlement, financial_report, mark_settlement_paid, process_webhook, simulate_test_payment

    repository, user_id = order_context
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PAYMENT_PROVIDER", "test")
    order, _ = repository.create_order(online_payload(user_id))
    with repository.sessions() as session:
        attempt = create_payment_attempt(session, order_id=order["order_id"], customer_user_id=user_id, idempotency_key=f"test-attempt:{user_id}")
        replay = create_payment_attempt(session, order_id=order["order_id"], customer_user_id=user_id, idempotency_key=f"test-attempt:{user_id}")
        assert replay["provider_order_id"] == attempt["provider_order_id"]
        captured = simulate_test_payment(session, order_id=order["order_id"], user_id=user_id, success=True)
        assert captured["payment_status"] == "paid"
        assert repository.get_order(order["order_id"], user_id=user_id, subdomain="test")["status"] == "confirmed"
        session.commit()

        provider = TestPaymentProvider()
        refund = create_refund(session, order_id=order["order_id"], actor_user_id=user_id, amount=Decimal("5.00"), reason="Test partial refund", idempotency_key=f"test-refund:{user_id}")
        replayed_refund = create_refund(session, order_id=order["order_id"], actor_user_id=user_id, amount=Decimal("5.00"), reason="Test partial refund", idempotency_key=f"test-refund:{user_id}")
        assert replayed_refund["refund_id"] == refund["refund_id"]
        refund_provider_id = "test_refund_" + __import__("hashlib").sha256(("test-refund:" + user_id).encode()).hexdigest()[:24]
        event = {"event": "refund.processed", "payload": {"refund": {"entity": {"id": refund_provider_id, "amount": 500, "currency": "INR", "status": "processed"}}}}
        body = json.dumps(event, separators=(",", ":")).encode()
        signature = provider.webhook_signature(body)
        event_id = f"test-event:{user_id}:refund"
        first = process_webhook(session, provider_name="test", event_id=event_id, raw_body=body, signature=signature)
        duplicate = process_webhook(session, provider_name="test", event_id=event_id, raw_body=body, signature=signature)
        assert first["duplicate"] is False
        assert duplicate["duplicate"] is True
        with pytest.raises(PermissionError, match="invalid_webhook_signature"):
            process_webhook(session, provider_name="test", event_id=f"test-event:{user_id}:invalid", raw_body=body, signature="invalid")
        assert refund["status"] == "pending"
        assert session.scalar(select(PaymentRefund).where(PaymentRefund.idempotency_key == f"test-refund:{user_id}")).status == "succeeded"
        session.commit()
        captured_attempt = session.scalar(select(PaymentAttempt).where(PaymentAttempt.order_id == order["order_id"]))
        late_failure = {"event": "payment.failed", "payload": {"payment": {"entity": {"order_id": captured_attempt.provider_order_id, "id": captured_attempt.provider_payment_id, "status": "failed"}}}}
        failed_body = json.dumps(late_failure, separators=(",", ":")).encode()
        stale = process_webhook(session, provider_name="test", event_id=f"test-event:{user_id}:late-failure", raw_body=failed_body, signature=provider.webhook_signature(failed_body))
        assert stale["status"] == "stale"
        assert stale["payment_status"] == "partially_refunded"
        session.commit()
        add_delivery_earning(session, order_id=order["order_id"], partner_user_id=f"partner:{user_id}", amount=Decimal("35.00"))
        add_delivery_earning(session, order_id=order["order_id"], partner_user_id=f"partner:{user_id}", amount=Decimal("35.00"))
        session.commit()
        assert session.scalar(select(FinancialLedgerEntry.id).where(FinancialLedgerEntry.idempotency_key == f"delivery:{order['order_id']}")) is not None
        with pytest.raises(ValueError, match="refund_amount_exceeds_remaining"):
            create_refund(session, order_id=order["order_id"], actor_user_id=user_id, amount=Decimal("1000.00"), reason="Excess test refund", idempotency_key=f"test-over-refund:{user_id}")
        report = financial_report(session, recipient_type="restaurant", recipient_id="test")
        assert sum((Decimal(row["amount"]) for row in report["entries"]), Decimal("0")) > 0
        session.commit()
        settlement = create_settlement(session, recipient_type="restaurant", recipient_id="test", idempotency_key=f"test-settlement:{user_id}:restaurant")
        assert Decimal(settlement["amount"]) > 0
        paid = mark_settlement_paid(session, settlement_id=settlement["settlement_id"], transaction_reference=f"test-bank-ref:{user_id}")
        assert paid["status"] == "paid"


def test_payment_failure_retry_and_expiry_are_durable(order_context, monkeypatch):
    from payment_service import create_payment_attempt, get_payment_summary, simulate_test_payment

    repository, user_id = order_context
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PAYMENT_PROVIDER", "test")
    order, _ = repository.create_order(online_payload(user_id))
    with repository.sessions() as session:
        first = create_payment_attempt(session, order_id=order["order_id"], customer_user_id=user_id, idempotency_key=f"failed-attempt:{user_id}:one")
        parallel_request = create_payment_attempt(session, order_id=order["order_id"], customer_user_id=user_id, idempotency_key=f"failed-attempt:{user_id}:parallel")
        assert parallel_request["provider_order_id"] == first["provider_order_id"]
        assert parallel_request["attempt_id"] == first["attempt_id"]
        failed = simulate_test_payment(session, order_id=order["order_id"], user_id=user_id, success=False)
        assert failed["payment_status"] == "failed"
        session.commit()
        retry = create_payment_attempt(session, order_id=order["order_id"], customer_user_id=user_id, idempotency_key=f"failed-attempt:{user_id}:two")
        assert retry["status"] == "pending"
        session.commit()
        attempt = session.scalar(select(PaymentAttempt).where(PaymentAttempt.provider_order_id == retry["provider_order_id"]))
        attempt.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()
        summary = get_payment_summary(session, order_id=order["order_id"], user_id=user_id)
        assert summary["attempts"][0]["status"] == "expired"
        session.commit()
        order_row = session.scalar(select(MenuOrder).where(MenuOrder.id == order["order_id"]))
        order_row.created_at = datetime.now(timezone.utc) - timedelta(minutes=31)
        session.commit()
        expired_order = get_payment_summary(session, order_id=order["order_id"], user_id=user_id)
        assert expired_order["order_status"] == "cancelled"
        assert expired_order["payment_status"] == "failed"


def test_financial_report_scopes_payment_records_and_filters_status(order_context, monkeypatch):
    from payment_service import create_payment_attempt, financial_report

    repository, user_id = order_context
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PAYMENT_PROVIDER", "test")
    owned, _ = repository.create_order(online_payload(user_id))
    other_payload = online_payload(user_id)
    other_payload["subdomain"] = f"other-{user_id[-8:]}"
    other_payload["idempotency_key"] += "-other"
    request = {key: value for key, value in other_payload.items() if key not in {"idempotency_key", "request_fingerprint"}}
    other_payload["request_fingerprint"] = request_fingerprint(request)
    other, _ = repository.create_order(other_payload)
    with repository.sessions() as session:
        create_payment_attempt(session, order_id=owned["order_id"], customer_user_id=user_id, idempotency_key=f"scope:{user_id}:owned")
        create_payment_attempt(session, order_id=other["order_id"], customer_user_id=user_id, idempotency_key=f"scope:{user_id}:other")
        report = financial_report(session, recipient_type="restaurant", recipient_id="test", status="pending")
        assert [payment["order_id"] for payment in report["payments"]] == [owned["order_id"]]


def test_concurrent_payment_and_refund_requests_are_idempotent(order_context, monkeypatch):
    from payment_service import create_payment_attempt, create_refund, simulate_test_payment

    repository, user_id = order_context
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PAYMENT_PROVIDER", "test")
    order, _ = repository.create_order(online_payload(user_id))

    def start(key):
        with repository.sessions() as session:
            return create_payment_attempt(session, order_id=order["order_id"], customer_user_id=user_id, idempotency_key=key)

    with ThreadPoolExecutor(max_workers=4) as pool:
        attempts = list(pool.map(start, [f"parallel:{user_id}:a", f"parallel:{user_id}:b", f"parallel:{user_id}:c", f"parallel:{user_id}:d"]))
    assert len({attempt["attempt_id"] for attempt in attempts}) == 1

    with repository.sessions() as session:
        assert simulate_test_payment(session, order_id=order["order_id"], user_id=user_id, success=True)["payment_status"] == "paid"

    def refund():
        with repository.sessions() as session:
            return create_refund(session, order_id=order["order_id"], actor_user_id=user_id, amount=Decimal("1.00"), reason="Concurrent idempotency test", idempotency_key=f"parallel-refund:{user_id}")

    with ThreadPoolExecutor(max_workers=4) as pool:
        refunds = list(pool.map(lambda _: refund(), range(4)))
    assert len({item["refund_id"] for item in refunds}) == 1


def test_restaurant_discovery_reads_and_paginates_postgres_catalog(order_context):
    catalog = PostgresCatalogRepository()
    rows = [row for row in catalog.list_restaurants() if row.get("is_active", True)]
    previous_override = app.dependency_overrides.get(get_catalog_repository)
    app.dependency_overrides[get_catalog_repository] = lambda: catalog
    try:
        client = TestClient(app)
        first_page = client.get("/restaurants", params={"limit": 1})
        assert first_page.status_code == 200
        first_body = first_page.json()
        assert first_body["total"] == len(rows)
        assert first_body["offset"] == 0
        assert first_body["limit"] == 1
        assert len(first_body["restaurants"]) == min(len(rows), 1)
        if rows:
            assert first_body["restaurants"][0]["subdomain"] == rows[0]["subdomain"]
        if len(rows) > 1:
            second_page = client.get("/restaurants", params={"offset": 1, "limit": 1})
            assert second_page.status_code == 200
            assert second_page.json()["restaurants"][0]["subdomain"] == rows[1]["subdomain"]
            assert second_page.json()["total"] == len(rows)
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_catalog_repository, None)
        else:
            app.dependency_overrides[get_catalog_repository] = previous_override
        catalog.engine.dispose()


def test_order_survives_fresh_repository_and_cancel_is_durable(order_context):
    first, user_id = order_context
    created, replayed = first.create_order(payload(user_id))
    assert replayed is False

    second = PostgresOrderRepository()
    assert second.get_order(
        created["order_id"], user_id=user_id, subdomain="test"
    ) == created
    with second.sessions() as session:
        stored_order = session.scalar(select(MenuOrder).where(MenuOrder.id == created["order_id"]))
        assert stored_order is not None
        assert json.loads(stored_order.delivery_address_json)["postal_code"] == "500001"

    cancelled = second.cancel_order(
        created["order_id"], user_id=user_id, subdomain="test"
    )
    assert cancelled["status"] == "cancelled"
    assert second.cancel_order(
        created["order_id"], user_id=user_id, subdomain="test"
    )["status"] == "cancelled"
    assert first.get_order(
        created["order_id"], user_id=user_id, subdomain="test"
    )["status"] == "cancelled"
    second.engine.dispose()


def test_failed_order_insert_rolls_back_the_entire_transaction(order_context):
    repository, user_id = order_context
    invalid_order = payload(user_id, quantity=0)

    with pytest.raises(OrderStorageUnavailable):
        repository.create_order(invalid_order)

    assert repository.get_idempotent_order(
        user_id=user_id,
        subdomain=invalid_order["subdomain"],
        idempotency_key=invalid_order["idempotency_key"],
        fingerprint=invalid_order["request_fingerprint"],
    ) is None
    with repository.sessions() as session:
        assert session.scalar(
            select(MenuOrder).where(MenuOrder.user_id == user_id)
        ) is None


def test_idempotency_replay_conflict_user_and_tenant_isolation(order_context):
    repository, user_id = order_context
    original = payload(user_id)
    created, _ = repository.create_order(original)

    replay = repository.get_idempotent_order(
        user_id=user_id,
        subdomain="test",
        idempotency_key=original["idempotency_key"],
        fingerprint=original["request_fingerprint"],
    )
    assert replay == created

    changed = payload(user_id, quantity=3)
    changed["idempotency_key"] = original["idempotency_key"]
    with pytest.raises(IdempotencyConflict):
        repository.get_idempotent_order(
            user_id=user_id,
            subdomain="test",
            idempotency_key=changed["idempotency_key"],
            fingerprint=changed["request_fingerprint"],
        )

    assert repository.get_order(
        created["order_id"], user_id="another-user", subdomain="test"
    ) is None
    assert repository.get_order(
        created["order_id"], user_id=user_id, subdomain="other-tenant"
    ) is None
    assert repository.get_idempotent_order(
        user_id="another-user",
        subdomain="test",
        idempotency_key=original["idempotency_key"],
        fingerprint=original["request_fingerprint"],
    ) is None

    other_tenant_payload = payload(user_id, subdomain="other-tenant")
    other_tenant_payload["idempotency_key"] = original["idempotency_key"]
    other_tenant_order, replayed = repository.create_order(other_tenant_payload)
    assert replayed is False
    assert other_tenant_order["order_id"] != created["order_id"]
    assert repository.get_idempotent_order(
        user_id=user_id,
        subdomain="other-tenant",
        idempotency_key=original["idempotency_key"],
        fingerprint=other_tenant_payload["request_fingerprint"],
    ) == other_tenant_order


def test_concurrent_same_key_creates_exactly_one_order(order_context):
    repository, user_id = order_context
    order = payload(user_id)

    def create():
        repository = PostgresOrderRepository()
        try:
            return repository.create_order(order)
        finally:
            repository.engine.dispose()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: create(), range(2)))

    assert results[0][0]["order_id"] == results[1][0]["order_id"]
    assert sorted(result[1] for result in results) == [False, True]
    repository.engine.dispose()


def test_concurrent_cancellation_preserves_cancelled_state(order_context):
    repository, user_id = order_context
    created, _ = repository.create_order(payload(user_id))

    def cancel():
        instance = PostgresOrderRepository()
        try:
            return instance.cancel_order(
                created["order_id"], user_id=user_id, subdomain="test"
            )
        finally:
            instance.engine.dispose()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: cancel(), range(2)))

    assert [result["status"] for result in results] == ["cancelled", "cancelled"]
    assert repository.get_order(
        created["order_id"], user_id=user_id, subdomain="test"
    )["status"] == "cancelled"


def test_concurrent_delivery_claim_is_locked_and_idempotent(order_context):
    repository, user_id = order_context
    order, _ = repository.create_order(payload(user_id))
    repository.transition_order(
        order["order_id"],
        user_id=user_id,
        subdomain="test",
        expected_status="confirmed",
        target_status="preparing",
        actor_user_id="restaurant-operator",
        actor_role="restaurant_partner",
        idempotency_key="restaurant-preparing-001",
    )
    repository.transition_order(
        order["order_id"],
        user_id=user_id,
        subdomain="test",
        expected_status="preparing",
        target_status="ready_for_pickup",
        actor_user_id="restaurant-operator",
        actor_role="restaurant_partner",
        idempotency_key="restaurant-ready-0001",
    )

    def claim(partner_id):
        independent = PostgresOrderRepository()
        try:
            return independent.transition_order(
                order["order_id"],
                user_id=user_id,
                subdomain="test",
                expected_status="ready_for_pickup",
                target_status="assigned_to_delivery",
                actor_user_id=partner_id,
                actor_role="delivery_partner",
                idempotency_key=f"delivery-claim-{partner_id}",
            )
        except IdempotencyConflict:
            return None
        finally:
            independent.engine.dispose()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, ("courier-one", "courier-two")))

    winners = [result for result in results if result is not None]
    assert len(winners) == 1
    claimed = winners[0]
    assert claimed["status"] == "assigned_to_delivery"
    assert claimed["delivery_partner_user_id"] in {"courier-one", "courier-two"}

    winner_id = claimed["delivery_partner_user_id"]
    winner_key = f"delivery-claim-{winner_id}"
    replay = repository.transition_order(
        order["order_id"],
        user_id=user_id,
        subdomain="test",
        expected_status="ready_for_pickup",
        target_status="assigned_to_delivery",
        actor_user_id=winner_id,
        actor_role="delivery_partner",
        idempotency_key=winner_key,
    )
    assert replay["status"] == "assigned_to_delivery"
    with repository.sessions() as session:
        events = session.scalars(
            select(MenuOrderLifecycleEvent).where(
                MenuOrderLifecycleEvent.order_id == order["order_id"],
                MenuOrderLifecycleEvent.to_status == "assigned_to_delivery",
            )
        ).all()
    assert len(events) == 1


def _proposed_substitution(repository, user_id: str, *, expires_at=None):
    order, _ = repository.create_order(payload(user_id, quantity=2))
    with repository.sessions() as session, session.begin():
        item = session.scalar(select(MenuOrderItem).where(MenuOrderItem.order_id == order["order_id"]))
        item.substitution_status = "proposed"
        item.substitute_item_id = "synthetic-substitute"
        item.substitute_title = "Synthetic Substitute"
        item.substitute_quantity = 2
        item.substitute_unit_price = 15
        item.substitution_note = "Synthetic proposal"
        item.substitution_expires_at = expires_at or datetime.now(timezone.utc) + timedelta(minutes=30)
        item_id = item.id
    return order, item_id


def _substitution_client(repository):
    previous_override = app.dependency_overrides.get(get_order_repository)
    app.dependency_overrides[get_order_repository] = lambda: repository
    return TestClient(app), previous_override


def _restore_repository_override(previous_override):
    if previous_override is None:
        app.dependency_overrides.pop(get_order_repository, None)
    else:
        app.dependency_overrides[get_order_repository] = previous_override


def _decision(client, order_id, item_id, user_id, key, *, approved=True, note="Approved"):
    return client.post(
        f"/orders/{order_id}/substitutions/{item_id}/decision",
        params={"subdomain": "test"},
        headers={"X-Menu-Service-Key": os.environ["MENU_SERVICE_API_KEY"], "Idempotency-Key": key},
        json={"user_id": user_id, "approved": approved, "note": note},
    )


def test_expired_substitution_is_committed_audited_and_retry_is_deterministic(order_context):
    repository, user_id = order_context
    order, item_id = _proposed_substitution(
        repository, user_id, expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)
    )
    with repository.sessions() as session:
        adjustments_before = session.execute(text("SELECT count(*) FROM menu_backend.inventory_adjustments")).scalar_one()
    client, previous_override = _substitution_client(repository)
    try:
        first = _decision(client, order["order_id"], item_id, user_id, "expiry-request-1")
        retry = _decision(client, order["order_id"], item_id, user_id, "expiry-request-1")
        alternate_key = _decision(client, order["order_id"], item_id, user_id, "expiry-request-2")
        assert [first.status_code, retry.status_code, alternate_key.status_code] == [409, 409, 409]
        assert first.json() == retry.json() == alternate_key.json()
        with repository.sessions() as session:
            item = session.get(MenuOrderItem, item_id)
            stored_order = session.get(MenuOrder, order["order_id"])
            events = session.execute(text("SELECT action,idempotency_key,payload_json FROM menu_backend.substitution_events WHERE order_id=:o AND order_item_id=:i ORDER BY id"), {"o": order["order_id"], "i": item_id}).mappings().all()
            adjustments = session.execute(text("SELECT count(*) FROM menu_backend.inventory_adjustments")).scalar_one()
        assert item.substitution_status == "unavailable"
        assert item.substitution_resolved_at is not None
        assert float(stored_order.subtotal) == float(order["subtotal"])
        assert float(stored_order.final_total) == float(order["final_total"])
        assert [(event["action"], event["idempotency_key"]) for event in events] == [("expiry", f"expiry:{item_id}")]
        assert json.loads(events[0]["payload_json"]) == {"order_id": order["order_id"], "item_id": item_id, "status": "expired"}
        assert adjustments == adjustments_before
    finally:
        _restore_repository_override(previous_override)


def test_concurrent_identical_substitution_decisions_replay_once(order_context):
    repository, user_id = order_context
    order, item_id = _proposed_substitution(repository, user_id)
    with repository.sessions() as session:
        adjustments_before = session.execute(text("SELECT count(*) FROM menu_backend.inventory_adjustments")).scalar_one()
    client, previous_override = _substitution_client(repository)
    try:
        def decide():
            return _decision(client, order["order_id"], item_id, user_id, "same-decision-key")

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: decide(), range(2)))
        assert [response.status_code for response in responses] == [200, 200]
        assert responses[0].json() == responses[1].json()
        with repository.sessions() as session:
            item = session.get(MenuOrderItem, item_id)
            stored_order = session.get(MenuOrder, order["order_id"])
            events = session.execute(text("SELECT payload_json FROM menu_backend.substitution_events WHERE order_id=:o AND order_item_id=:i AND action='decision'"), {"o": order["order_id"], "i": item_id}).scalars().all()
            adjustments = session.execute(text("SELECT count(*) FROM menu_backend.inventory_adjustments")).scalar_one()
        assert item.substitution_status == "approved"
        assert float(stored_order.subtotal) == float(order["subtotal"]) + 5
        assert float(stored_order.final_total) == float(order["final_total"]) + 5
        assert len(events) == 1
        assert json.loads(events[0])["request"] == {"user_id": user_id, "approved": True, "note": "Approved"}
        assert adjustments == adjustments_before
    finally:
        _restore_repository_override(previous_override)


def test_concurrent_conflicting_substitution_decisions_have_one_winner(order_context):
    repository, user_id = order_context
    order, item_id = _proposed_substitution(repository, user_id)
    client, previous_override = _substitution_client(repository)
    try:
        def decide(approved, key):
            return _decision(client, order["order_id"], item_id, user_id, key, approved=approved)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(decide, True, "conflict-approve-key"),
                pool.submit(decide, False, "conflict-reject-key"),
            ]
            responses = [future.result() for future in futures]
        assert sorted(response.status_code for response in responses) == [200, 409]
        with repository.sessions() as session:
            item = session.get(MenuOrderItem, item_id)
            stored_order = session.get(MenuOrder, order["order_id"])
            events = session.execute(text("SELECT payload_json FROM menu_backend.substitution_events WHERE order_id=:o AND order_item_id=:i AND action='decision'"), {"o": order["order_id"], "i": item_id}).scalars().all()
        assert len(events) == 1
        winner = json.loads(events[0])["request"]["approved"]
        assert item.substitution_status == ("approved" if winner else "rejected")
        assert float(stored_order.subtotal) == float(order["subtotal"]) + (5 if winner else 0)
    finally:
        _restore_repository_override(previous_override)


def test_substitution_key_payload_mismatch_and_new_key_cannot_change_decision(order_context):
    repository, user_id = order_context
    order, item_id = _proposed_substitution(repository, user_id)
    client, previous_override = _substitution_client(repository)
    try:
        approved = _decision(client, order["order_id"], item_id, user_id, "decision-payload-key")
        mismatched_replay = _decision(client, order["order_id"], item_id, user_id, "decision-payload-key", note="Changed")
        changed_decision = _decision(client, order["order_id"], item_id, user_id, "another-decision-key", approved=False)
        assert approved.status_code == 200
        assert mismatched_replay.status_code == 409
        assert changed_decision.status_code == 409
        with repository.sessions() as session:
            item = session.get(MenuOrderItem, item_id)
            stored_order = session.get(MenuOrder, order["order_id"])
            events = session.execute(text("SELECT count(*) FROM menu_backend.substitution_events WHERE order_id=:o AND order_item_id=:i AND action='decision'"), {"o": order["order_id"], "i": item_id}).scalar_one()
        assert item.substitution_status == "approved"
        assert float(stored_order.subtotal) == float(order["subtotal"]) + 5
        assert events == 1
    finally:
        _restore_repository_override(previous_override)
