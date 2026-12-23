"""Durable menu-owned order storage and idempotency."""

from __future__ import annotations

from datetime import datetime, timezone
import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Protocol
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    select,
    text,
)
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker
from fastapi import HTTPException
from functools import lru_cache


MENU_SCHEMA = "menu_backend"
_SUPABASE_HOST_SUFFIXES = (".supabase.com", ".supabase.co")
_SUPABASE_CA_CERT_PATH = (
    Path(__file__).resolve().parent
    / "certs"
    / "supabase-root-ca-2021.crt"
)
_SUPABASE_CA_SHA256 = "807025AD50D4ED219D2C9C7D299C004F824EB00CF7F65AFEF607D07B72E6CAFA"
_PEM_CERTIFICATE = re.compile(
    rb"-----BEGIN CERTIFICATE-----\s*(.*?)\s*-----END CERTIFICATE-----",
    re.DOTALL,
)


def _validate_supabase_ca_certificate(certificate_path: Path = _SUPABASE_CA_CERT_PATH) -> Path:
    """Require the same fingerprint-pinned public root CA as the AI backend."""
    try:
        certificate_data = certificate_path.read_bytes()
    except OSError:
        raise RuntimeError("The Supabase root CA certificate is missing or unreadable.") from None

    certificates = _PEM_CERTIFICATE.findall(certificate_data)
    if len(certificates) != 1:
        raise RuntimeError("The Supabase root CA certificate file is invalid.")
    try:
        encoded = re.sub(rb"\s+", b"", certificates[0])
        certificate_der = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise RuntimeError("The Supabase root CA certificate file is invalid.") from None
    if hashlib.sha256(certificate_der).hexdigest().upper() != _SUPABASE_CA_SHA256:
        raise RuntimeError("The Supabase root CA certificate does not match the verified certificate.")
    return certificate_path.resolve()


def normalize_database_url(url: str) -> str:
    """Select psycopg and verify Supabase TLS chain and hostname strictly."""
    parsed = make_url(url)
    if parsed.drivername in {"postgres", "postgresql"}:
        parsed = parsed.set(drivername="postgresql+psycopg")
    host = (parsed.host or "").casefold()
    if host.endswith(_SUPABASE_HOST_SUFFIXES):
        certificate_path = _validate_supabase_ca_certificate()
        parsed = parsed.update_query_dict(
            {"sslmode": "verify-full", "sslrootcert": str(certificate_path)}
        )
    return parsed.render_as_string(hide_password=False)


def redact_database_url(url: str) -> str:
    """Return a diagnostic URL with both username and password removed."""
    parsed = make_url(url)
    return parsed.set(username="[redacted]", password="[redacted]").render_as_string(
        hide_password=False
    )


class OrderBase(DeclarativeBase):
    pass


class MenuOrder(OrderBase):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "subdomain", "idempotency_key",
            name="uq_menu_order_idempotency_scope",
        ),
        CheckConstraint(
            "status IN ('confirmed', 'preparing', 'ready_for_pickup', "
            "'assigned_to_delivery', 'delivery_accepted', 'picked_up', "
            "'out_for_delivery', 'delivered', 'failed_delivery', 'rejected', 'cancelled', 'payment_pending')",
            name="ck_menu_order_status",
        ),
        CheckConstraint("subtotal >= 0", name="ck_menu_order_subtotal_nonnegative"),
        CheckConstraint("discount_amount >= 0", name="ck_menu_order_discount_nonnegative"),
        CheckConstraint("discount_amount <= subtotal", name="ck_menu_order_discount_lte_subtotal"),
        CheckConstraint(
            "loyalty_discount_amount >= 0",
            name="ck_menu_order_loyalty_discount_nonnegative",
        ),
        CheckConstraint(
            "loyalty_points_redeemed >= 0",
            name="ck_menu_order_loyalty_points_nonnegative",
        ),
        CheckConstraint(
            "discount_amount + loyalty_discount_amount <= subtotal",
            name="ck_menu_order_combined_discount_lte_subtotal",
        ),
        CheckConstraint("final_total >= 0", name="ck_menu_order_final_total_nonnegative"),
        CheckConstraint("payment_status IN ('cod_due', 'pending', 'paid', 'failed', 'refunded', 'partially_refunded')", name="ck_menu_order_payment_status"),
        {"schema": MENU_SCHEMA},
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    subdomain: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    restaurant_name: Mapped[str] = mapped_column(String(255), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    subtotal: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    discount_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    loyalty_discount_amount: Mapped[float] = mapped_column(
        Numeric(12, 2), nullable=False, default=0
    )
    loyalty_points_redeemed: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    final_total: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    payment_method: Mapped[str] = mapped_column(String(24), nullable=False, default="cash_on_delivery")
    payment_status: Mapped[str] = mapped_column(String(24), nullable=False, default="cod_due")
    commission_rate: Mapped[float] = mapped_column(Numeric(7, 4), nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    coupon_code: Mapped[str | None] = mapped_column(String(64))
    delivery_address_json: Mapped[str | None] = mapped_column(Text)
    delivery_partner_user_id: Mapped[str | None] = mapped_column(String(128))
    cancellation_reason: Mapped[str | None] = mapped_column(String(255))
    substitution_preference: Mapped[str] = mapped_column(String(24), nullable=False, default="ask_customer")
    substitution_notes: Mapped[str | None] = mapped_column(String(500))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    items: Mapped[list["MenuOrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", lazy="selectin",
        order_by="MenuOrderItem.position",
    )


class MenuOrderItem(OrderBase):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_menu_order_item_quantity_positive"),
        CheckConstraint("unit_price >= 0", name="ck_menu_order_item_price_nonnegative"),
        UniqueConstraint("order_id", "position", name="uq_menu_order_item_position"),
        {"schema": MENU_SCHEMA},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(
        String(40), ForeignKey(f"{MENU_SCHEMA}.orders.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    item_id: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    variation_json: Mapped[str | None] = mapped_column(Text)
    substitution_status: Mapped[str] = mapped_column(String(20), nullable=False, default="none")
    substitute_item_id: Mapped[str | None] = mapped_column(String(255))
    substitute_title: Mapped[str | None] = mapped_column(String(500))
    substitute_quantity: Mapped[int | None] = mapped_column(Integer)
    substitute_unit_price: Mapped[float | None] = mapped_column(Numeric(12, 2))
    substitution_note: Mapped[str | None] = mapped_column(String(500))
    substitution_resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    substitution_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    order: Mapped[MenuOrder] = relationship(back_populates="items")


class MenuOrderLifecycleEvent(OrderBase):
    __tablename__ = "order_lifecycle_events"
    __table_args__ = (
        UniqueConstraint(
            "order_id",
            "idempotency_key",
            name="uq_menu_order_lifecycle_order_key",
        ),
        {"schema": MENU_SCHEMA},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(
        String(40), ForeignKey(f"{MENU_SCHEMA}.orders.id", ondelete="CASCADE"),
        nullable=False,
    )
    from_status: Mapped[str | None] = mapped_column(String(32))
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class OrderRepository(Protocol):
    def health(self) -> bool: ...
    def get_idempotent_order(
        self, *, user_id: str, subdomain: str, idempotency_key: str,
        fingerprint: str,
    ) -> dict[str, Any] | None: ...
    def create_order(self, order: dict[str, Any]) -> tuple[dict[str, Any], bool]: ...
    def get_order(self, order_id: str, *, user_id: str, subdomain: str) -> dict[str, Any] | None: ...
    def cancel_order(self, order_id: str, *, user_id: str, subdomain: str) -> dict[str, Any] | None: ...
    def transition_order(
        self, order_id: str, *, user_id: str, subdomain: str, expected_status: str,
        target_status: str, actor_user_id: str, actor_role: str, idempotency_key: str,
    ) -> dict[str, Any] | None: ...


def request_fingerprint(order: dict[str, Any]) -> str:
    normalized = json.dumps(order, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def serialize_order(order: MenuOrder) -> dict[str, Any]:
    return {
        "order_id": order.id,
        "restaurant_name": order.restaurant_name,
        "subdomain": order.subdomain,
        "items": [
            {
                "item_id": item.substitute_item_id if item.substitution_status == "approved" else item.item_id,
                "title": item.substitute_title if item.substitution_status == "approved" else item.title,
                "quantity": item.substitute_quantity if item.substitution_status == "approved" else item.quantity,
                "base_price": float(item.substitute_unit_price if item.substitution_status == "approved" else item.unit_price),
                "variation": json.loads(item.variation_json) if item.variation_json else None,
                "original_item_id": item.item_id,
                "substitution_status": item.substitution_status,
                "substitution_note": item.substitution_note,
            }
            for item in order.items
        ],
        "subtotal": float(order.subtotal),
        "discount_amount": float(order.discount_amount),
        "loyalty_discount_amount": float(order.loyalty_discount_amount),
        "loyalty_points_redeemed": order.loyalty_points_redeemed,
        "final_total": float(order.final_total),
        "payment_method": order.payment_method,
        "payment_status": order.payment_status,
        "currency": order.currency,
        "coupon_code": order.coupon_code,
        "substitution_preference": order.substitution_preference,
        "substitution_notes": order.substitution_notes,
        "status": order.status,
        "delivery_partner_user_id": order.delivery_partner_user_id,
    }


class PostgresOrderRepository:
    """Uses only menu-backend-owned tables in the dedicated schema."""

    def __init__(self, database_url: str | None = None):
        url = database_url or os.getenv("MENU_DATABASE_URL", "")
        if not url:
            raise RuntimeError("Menu order storage is not configured.")
        url = normalize_database_url(url)
        self.engine = create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    def health(self) -> bool:
        try:
            with self.engine.connect() as connection:
                connection.execute(text("SELECT 1"))
                # Readiness requires the independently migrated schema, not
                # just a reachable PostgreSQL server.
                # Read the menu service's independent Alembic history. The
                # AI backend owns the unqualified ``alembic_version`` table.
                revision = connection.scalar(text(
                    "SELECT version_num FROM menu_backend_alembic_version"
                ))
                if not isinstance(revision, str) or not revision.strip():
                    raise OrderStorageUnavailable
                connection.execute(text(
                    "SELECT id, user_id, subdomain, idempotency_key, "
                    "request_fingerprint, status, discount_amount, final_total, coupon_code, "
                    "loyalty_discount_amount, loyalty_points_redeemed, "
                    "delivery_partner_user_id "
                    "FROM menu_backend.orders LIMIT 0"
                ))
                connection.execute(text(
                    "SELECT id, order_id, position, item_id, title, quantity, "
                    "unit_price, variation_json FROM menu_backend.order_items LIMIT 0"
                ))
                connection.execute(text(
                    "SELECT id, order_id, from_status, to_status, actor_user_id, "
                    "actor_role, idempotency_key FROM menu_backend.order_lifecycle_events LIMIT 0"
                ))
            return True
        except OrderStorageUnavailable:
            raise
        except SQLAlchemyError as exc:
            raise OrderStorageUnavailable from exc

    def get_idempotent_order(
        self, *, user_id: str, subdomain: str, idempotency_key: str,
        fingerprint: str,
    ) -> dict[str, Any] | None:
        try:
            with self.sessions() as session:
                previous = session.scalar(select(MenuOrder).where(
                    MenuOrder.user_id == user_id,
                    MenuOrder.subdomain == subdomain,
                    MenuOrder.idempotency_key == idempotency_key,
                ))
                if previous is None:
                    return None
                if previous.request_fingerprint != fingerprint:
                    raise IdempotencyConflict
                return serialize_order(previous)
        except IdempotencyConflict:
            raise
        except SQLAlchemyError as exc:
            raise OrderStorageUnavailable from exc

    def create_order(self, order: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        fingerprint = order["request_fingerprint"]
        scope = (
            MenuOrder.user_id == order["user_id"],
            MenuOrder.subdomain == order["subdomain"],
            MenuOrder.idempotency_key == order["idempotency_key"],
        )
        try:
            with self.sessions() as session, session.begin():
                previous = session.scalar(select(MenuOrder).where(*scope))
                if previous:
                    if previous.request_fingerprint != fingerprint:
                        raise IdempotencyConflict
                    return serialize_order(previous), True

                # Inventory is optional. When enabled, consume all requested
                # quantities under row locks in this same transaction so two
                # concurrent checkouts cannot oversell the item.
                quantities: dict[str, int] = {}
                for item in order["items"]:
                    quantities[item["item_id"]] = quantities.get(item["item_id"], 0) + int(item["quantity"])
                for item_id, quantity in quantities.items():
                    inventory = session.execute(text("""
                        SELECT id, stock_quantity FROM menu_backend.inventory_items
                        WHERE restaurant_subdomain=:s AND item_id=:i AND track_inventory=true
                        FOR UPDATE
                    """), {"s": order["subdomain"], "i": item_id}).mappings().first()
                    if inventory is None:
                        continue
                    remaining = int(inventory["stock_quantity"]) - quantity
                    if remaining < 0:
                        raise InsufficientInventory("Insufficient inventory for one or more menu items.")
                    session.execute(text("UPDATE menu_backend.inventory_items SET stock_quantity=:q, updated_at=now() WHERE id=:id"), {"q": remaining, "id": inventory["id"]})
                    session.execute(text("INSERT INTO menu_backend.inventory_adjustments (inventory_item_id,delta,resulting_quantity,reason,actor_user_id) VALUES (:id,:d,:q,:r,:u)"), {"id": inventory["id"], "d": -quantity, "q": remaining, "r": "Customer order", "u": order["user_id"]})
                    if remaining == 0:
                        session.execute(text("UPDATE menu_backend.menu_items SET is_available=false WHERE id=:i AND restaurant_subdomain=:s"), {"i": item_id, "s": order["subdomain"]})

                record = MenuOrder(
                    id=f"ORD-{uuid4().hex.upper()}",
                    user_id=order["user_id"],
                    subdomain=order["subdomain"],
                    restaurant_name=order["restaurant_name"],
                    idempotency_key=order["idempotency_key"],
                    request_fingerprint=fingerprint,
                    status="payment_pending" if order.get("payment_method", "cash_on_delivery") == "online" else "confirmed",
                    subtotal=order["subtotal"],
                    discount_amount=order.get("discount_amount", 0),
                    loyalty_discount_amount=order.get(
                        "loyalty_discount_amount", 0
                    ),
                    loyalty_points_redeemed=order.get(
                        "loyalty_points_redeemed", 0
                    ),
                    final_total=order.get("final_total", order["subtotal"]),
                    payment_method=order.get("payment_method", "cash_on_delivery"),
                    payment_status="pending" if order.get("payment_method") == "online" else "cod_due",
                    commission_rate=order.get("commission_rate", 0),
                    coupon_code=order.get("coupon_code"),
                    substitution_preference=order.get("substitution_preference", "ask_customer"),
                    substitution_notes=order.get("substitution_notes"),
                    delivery_address_json=(
                        json.dumps(order["delivery_address"], sort_keys=True, separators=(",", ":"))
                        if order.get("delivery_address") is not None else None
                    ),
                )
                record.items = [
                    MenuOrderItem(
                        position=position,
                        item_id=item["item_id"],
                        title=item["title"],
                        quantity=item["quantity"],
                        unit_price=item["base_price"],
                        variation_json=(
                            json.dumps(item["variation"], sort_keys=True)
                            if item.get("variation") is not None else None
                        ),
                    )
                    for position, item in enumerate(order["items"])
                ]
                session.add(record)
                session.flush()
                session.add(
                    MenuOrderLifecycleEvent(
                        order_id=record.id,
                        from_status=None,
                        to_status=record.status,
                        actor_user_id=record.user_id,
                        actor_role="customer",
                        idempotency_key=(
                            "initial:"
                            + hashlib.sha256(
                                record.idempotency_key.encode("utf-8")
                            ).hexdigest()
                        ),
                    )
                )
                session.flush()
                result = serialize_order(record)
            return result, False
        except IdempotencyConflict:
            raise
        except IntegrityError:
            # A concurrent request won the unique-key race. Read its committed result.
            try:
                with self.sessions() as session:
                    previous = session.scalar(select(MenuOrder).where(*scope))
                    if previous is None:
                        raise OrderStorageUnavailable
                    if previous.request_fingerprint != fingerprint:
                        raise IdempotencyConflict
                    return serialize_order(previous), True
            except (IdempotencyConflict, OrderStorageUnavailable):
                raise
            except SQLAlchemyError as exc:
                raise OrderStorageUnavailable from exc
        except ValueError as exc:
            raise OrderStorageUnavailable from exc
        except SQLAlchemyError as exc:
            raise OrderStorageUnavailable from exc

    def get_order(self, order_id: str, *, user_id: str, subdomain: str) -> dict[str, Any] | None:
        try:
            with self.sessions() as session:
                order = session.scalar(select(MenuOrder).where(
                    MenuOrder.id == order_id,
                    MenuOrder.user_id == user_id,
                    MenuOrder.subdomain == subdomain,
                ))
                return serialize_order(order) if order else None
        except SQLAlchemyError as exc:
            raise OrderStorageUnavailable from exc

    def cancel_order(self, order_id: str, *, user_id: str, subdomain: str) -> dict[str, Any] | None:
        try:
            with self.sessions() as session, session.begin():
                order = session.scalar(select(MenuOrder).where(
                    MenuOrder.id == order_id,
                    MenuOrder.user_id == user_id,
                    MenuOrder.subdomain == subdomain,
                ).with_for_update())
                if order is None:
                    return None
                if order.status in {"confirmed", "payment_pending"}:
                    previous_status = order.status
                    self._restore_inventory(session, order)
                    order.status = "cancelled"
                    order.cancelled_at = datetime.now(timezone.utc)
                    order.updated_at = datetime.now(timezone.utc)
                    session.add(
                        MenuOrderLifecycleEvent(
                            order_id=order.id,
                            from_status=previous_status,
                            to_status="cancelled",
                            actor_user_id=user_id,
                            actor_role="customer",
                            idempotency_key=(
                                "legacy-cancel:"
                                + hashlib.sha256(
                                    f"{user_id}:{order_id}".encode("utf-8")
                                ).hexdigest()
                            ),
                        )
                    )
                # Cancellation is idempotent so a lost response can be retried safely.
                return serialize_order(order)
        except SQLAlchemyError as exc:
            raise OrderStorageUnavailable from exc

    def transition_order(
        self,
        order_id: str,
        *,
        user_id: str,
        subdomain: str,
        expected_status: str,
        target_status: str,
        actor_user_id: str,
        actor_role: str,
        idempotency_key: str,
    ) -> dict[str, Any] | None:
        transitions = {
            "customer": {"confirmed": {"cancelled"}},
            "restaurant_partner": {
                "confirmed": {"preparing", "rejected"},
                "preparing": {"ready_for_pickup"},
            },
            "delivery_partner": {
                "ready_for_pickup": {"assigned_to_delivery"},
                "assigned_to_delivery": {"delivery_accepted"},
                "delivery_accepted": {"picked_up"},
                "picked_up": {"out_for_delivery"},
                "out_for_delivery": {"delivered", "failed_delivery"},
                "failed_delivery": {"assigned_to_delivery"},
            },
            "administrator": {"failed_delivery": {"assigned_to_delivery"}},
        }
        try:
            with self.sessions() as session, session.begin():
                previous_event = session.scalar(
                    select(MenuOrderLifecycleEvent).where(
                        MenuOrderLifecycleEvent.order_id == order_id,
                        MenuOrderLifecycleEvent.idempotency_key == idempotency_key,
                    )
                )
                if previous_event is not None:
                    if (
                        previous_event.to_status != target_status
                        or previous_event.actor_user_id != actor_user_id
                        or previous_event.actor_role != actor_role
                        or previous_event.from_status != expected_status
                    ):
                        raise IdempotencyConflict
                    order = session.scalar(
                        select(MenuOrder).where(
                            MenuOrder.id == order_id,
                            MenuOrder.user_id == user_id,
                            MenuOrder.subdomain == subdomain,
                        )
                    )
                    return serialize_order(order) if order else None

                order = session.scalar(
                    select(MenuOrder)
                    .where(
                        MenuOrder.id == order_id,
                        MenuOrder.user_id == user_id,
                        MenuOrder.subdomain == subdomain,
                    )
                    .with_for_update()
                )
                if order is None:
                    return None
                if order.status != expected_status:
                    raise IdempotencyConflict
                if target_status not in transitions.get(actor_role, {}).get(order.status, set()):
                    raise IdempotencyConflict
                if actor_role == "customer" and actor_user_id != order.user_id:
                    raise IdempotencyConflict
                if actor_role == "administrator" and target_status != "assigned_to_delivery":
                    raise IdempotencyConflict
                if actor_role == "restaurant_partner" and subdomain != order.subdomain:
                    raise IdempotencyConflict
                if actor_role == "delivery_partner":
                    if target_status == "assigned_to_delivery":
                        if order.delivery_partner_user_id is not None:
                            raise IdempotencyConflict
                        order.delivery_partner_user_id = actor_user_id
                    elif order.delivery_partner_user_id != actor_user_id:
                        raise IdempotencyConflict
                elif actor_role == "administrator" and target_status == "assigned_to_delivery":
                    order.delivery_partner_user_id = None
                order.status = target_status
                order.updated_at = datetime.now(timezone.utc)
                if target_status in {"cancelled", "rejected"}:
                    self._restore_inventory(session, order)
                    order.cancelled_at = datetime.now(timezone.utc)
                session.add(
                    MenuOrderLifecycleEvent(
                        order_id=order.id,
                        from_status=expected_status,
                        to_status=target_status,
                        actor_user_id=actor_user_id,
                        actor_role=actor_role,
                        idempotency_key=idempotency_key,
                    )
                )
                session.flush()
                return serialize_order(order)
        except IdempotencyConflict:
            raise
        except SQLAlchemyError as exc:
            raise OrderStorageUnavailable from exc

    @staticmethod
    def _restore_inventory(session, order: MenuOrder) -> None:
        """Return stock consumed by this order exactly once on cancellation/rejection."""
        for item in order.items:
            item_id = item.substitute_item_id if item.substitution_status == "approved" else item.item_id
            quantity_to_restore = item.substitute_quantity if item.substitution_status == "approved" else item.quantity
            inventory = session.execute(text("""
                SELECT id, stock_quantity FROM menu_backend.inventory_items
                WHERE restaurant_subdomain=:s AND item_id=:i AND track_inventory=true
                FOR UPDATE
            """), {"s": order.subdomain, "i": item_id}).mappings().first()
            if inventory is None:
                continue
            quantity = int(inventory["stock_quantity"]) + int(quantity_to_restore)
            session.execute(text("UPDATE menu_backend.inventory_items SET stock_quantity=:q, updated_at=now() WHERE id=:id"), {"q": quantity, "id": inventory["id"]})
            session.execute(text("INSERT INTO menu_backend.inventory_adjustments (inventory_item_id,delta,resulting_quantity,reason,actor_user_id) VALUES (:id,:d,:q,:r,:u)"), {"id": inventory["id"], "d": quantity_to_restore, "q": quantity, "r": f"Order {order.id} cancellation release", "u": order.user_id})
            session.execute(text("UPDATE menu_backend.menu_items SET is_available=true WHERE id=:i AND restaurant_subdomain=:s"), {"i": item_id, "s": order.subdomain})


class IdempotencyConflict(Exception):
    pass


class InsufficientInventory(Exception):
    pass


class OrderStorageUnavailable(Exception):
    pass


@lru_cache(maxsize=1)
def get_order_repository() -> OrderRepository:
    try:
        return PostgresOrderRepository()
    except (RuntimeError, ArgumentError) as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                "Order storage is not configured. Set MENU_DATABASE_URL to "
                "enable persisted orders."
            ),
        ) from exc
