"""Server-authoritative promotion and loyalty business rules."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP
import re
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.db.models import (
    LoyaltyConfiguration,
    LoyaltyRedemptionReservation,
    LoyaltyTransaction,
    OrderHistory,
    Promotion,
    PromotionRedemption,
    User,
)

MONEY = Decimal("0.01")
# Online payment remains retryable for 30 minutes, so reserved discounts and
# loyalty points must remain held for the same bounded order lifetime.
RESERVATION_LIFETIME = timedelta(minutes=30)
_CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{2,63}$")
PROMOTION_ADMIN_PERMISSION = "promotion:manage"


@dataclass(frozen=True)
class PromotionAdminPrincipal:
    """Authorization context issued only by a trusted campaign-management caller."""

    user_id: int
    permissions: frozenset[str]


class PromotionError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def normalize_coupon_code(value: str) -> str:
    if not isinstance(value, str):
        raise PromotionError("invalid_code", "Enter a valid coupon code.")
    normalized = value.strip().upper()
    if not _CODE_PATTERN.fullmatch(normalized):
        raise PromotionError("invalid_code", "Enter a valid coupon code.")
    return normalized


def money(value: Any) -> Decimal:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise PromotionError("invalid_amount", "The order amount is invalid.") from exc
    if not amount.is_finite() or amount < 0:
        raise PromotionError("invalid_amount", "The order amount is invalid.")
    return amount.quantize(MONEY, rounding=ROUND_HALF_UP)


def _lock_loyalty_user(db: Session, *, user_id: int) -> User:
    user = db.scalar(
        select(User).where(User.id == user_id).with_for_update()
    )
    if user is None:
        raise PromotionError("customer_not_found", "The customer account could not be verified.")
    return user


def _active_reserved_points(
    db: Session,
    *,
    user_id: int,
    now: datetime,
    exclude_idempotency_key: str | None = None,
) -> int:
    reservation_conditions = [
        LoyaltyRedemptionReservation.user_id == user_id,
        LoyaltyRedemptionReservation.status == "reserved",
        LoyaltyRedemptionReservation.reservation_expires_at > now,
    ]
    if exclude_idempotency_key is not None:
        reservation_conditions.append(
            LoyaltyRedemptionReservation.idempotency_key != exclude_idempotency_key
        )
    redemption_reservations = db.scalar(
        select(func.coalesce(func.sum(LoyaltyRedemptionReservation.points), 0)).where(
            *reservation_conditions
        )
    ) or 0
    legacy_reservations = db.scalar(
        select(func.coalesce(func.sum(-LoyaltyTransaction.points), 0)).where(
            LoyaltyTransaction.user_id == user_id,
            LoyaltyTransaction.status == "reserved",
            LoyaltyTransaction.points < 0,
        )
    ) or 0
    return int(redemption_reservations) + int(legacy_reservations)


def _posted_loyalty_balance(db: Session, *, user_id: int) -> int:
    return int(db.scalar(
        select(func.coalesce(func.sum(LoyaltyTransaction.points), 0)).where(
            LoyaltyTransaction.user_id == user_id,
            LoyaltyTransaction.status == "posted",
        )
    ) or 0)


def _redemption_configuration(db: Session) -> LoyaltyConfiguration:
    configuration = db.get(LoyaltyConfiguration, 1)
    if (
        configuration is None
        or not configuration.is_enabled
        or configuration.redemption_currency_per_point <= 0
        or configuration.minimum_redemption_points <= 0
        or configuration.max_redemption_points_per_order <= 0
        or configuration.max_redemption_percent <= 0
    ):
        raise PromotionError(
            "redemption_unavailable",
            "Loyalty point redemption is not currently configured.",
        )
    return configuration


def _calculate_loyalty_discount(
    configuration: LoyaltyConfiguration,
    *,
    points: int,
    eligible_subtotal: Decimal,
) -> Decimal:
    if isinstance(points, bool) or not isinstance(points, int) or points <= 0:
        raise PromotionError("invalid_points", "Choose a positive whole number of loyalty points.")
    if points < configuration.minimum_redemption_points:
        raise PromotionError(
            "minimum_points",
            f"Redeem at least {configuration.minimum_redemption_points} points.",
        )
    if points > configuration.max_redemption_points_per_order:
        raise PromotionError(
            "maximum_points",
            "The requested points exceed the per-order redemption limit.",
        )
    eligible = money(eligible_subtotal)
    if eligible <= 0:
        raise PromotionError(
            "no_eligible_subtotal",
            "Loyalty points cannot be redeemed against a zero eligible subtotal.",
        )
    rate = Decimal(str(configuration.redemption_currency_per_point))
    discount = money(Decimal(points) * rate)
    maximum_discount = (
        eligible * Decimal(str(configuration.max_redemption_percent)) / Decimal("100")
    ).quantize(MONEY, rounding=ROUND_DOWN)
    if discount > maximum_discount or discount > eligible:
        raise PromotionError(
            "maximum_discount",
            "The requested points exceed the maximum eligible order discount.",
        )
    return discount


def quote_loyalty_redemption(
    db: Session,
    *,
    user_id: int,
    points: int,
    eligible_subtotal: Decimal | str | float,
    idempotency_key: str | None = None,
    now: datetime | None = None,
) -> Decimal:
    """Preview a redemption; checkout reserves and validates the balance again."""
    current_time = now or datetime.now(timezone.utc)
    eligible = money(eligible_subtotal)
    if idempotency_key:
        existing_reservation = db.scalar(
            select(LoyaltyRedemptionReservation).where(
                LoyaltyRedemptionReservation.user_id == user_id,
                LoyaltyRedemptionReservation.idempotency_key == idempotency_key,
                LoyaltyRedemptionReservation.status == "reserved",
                LoyaltyRedemptionReservation.reservation_expires_at > current_time,
            )
        )
        if (
            existing_reservation is not None
            and existing_reservation.points == points
            and money(existing_reservation.eligible_subtotal) == eligible
        ):
            return money(existing_reservation.discount_amount)

    configuration = _redemption_configuration(db)
    discount = _calculate_loyalty_discount(
        configuration,
        points=points,
        eligible_subtotal=eligible,
    )
    available = max(
        _posted_loyalty_balance(db, user_id=user_id)
        - _active_reserved_points(db, user_id=user_id, now=current_time),
        0,
    )
    if points > available:
        raise PromotionError(
            "insufficient_points",
            "Your available loyalty balance is not enough for this redemption.",
        )
    return discount


def reserve_loyalty_redemption(
    db: Session,
    *,
    user_id: int,
    points: int,
    subtotal: Decimal | str | float,
    coupon_discount: Decimal | str | float,
    idempotency_key: str,
    now: datetime | None = None,
) -> LoyaltyRedemptionReservation:
    """Reserve points under a per-customer lock before the upstream order call."""
    current_time = now or datetime.now(timezone.utc)
    if not idempotency_key or len(idempotency_key) > 128:
        raise PromotionError("invalid_checkout_key", "The checkout key is invalid.")
    _lock_loyalty_user(db, user_id=user_id)
    existing = db.scalar(
        select(LoyaltyRedemptionReservation)
        .where(
            LoyaltyRedemptionReservation.user_id == user_id,
            LoyaltyRedemptionReservation.idempotency_key == idempotency_key,
        )
        .with_for_update()
    )
    if existing is not None and existing.status == "redeemed":
        if existing.points != points:
            raise PromotionError(
                "checkout_key_conflict",
                "This checkout key already used a different loyalty redemption.",
            )
        return existing
    if (
        existing is not None
        and existing.status == "reserved"
        and existing.reservation_expires_at is not None
        and _aware(existing.reservation_expires_at) > current_time
    ):
        if existing.points != points:
            raise PromotionError(
                "checkout_key_conflict",
                "This checkout key already reserved a different number of points.",
            )
        return existing

    order_subtotal = money(subtotal)
    coupon_amount = money(coupon_discount)
    if coupon_amount > order_subtotal:
        raise PromotionError("invalid_amount", "The coupon discount exceeds the order subtotal.")
    eligible_subtotal = (order_subtotal - coupon_amount).quantize(
        MONEY, rounding=ROUND_HALF_UP
    )
    configuration = _redemption_configuration(db)
    discount = _calculate_loyalty_discount(
        configuration,
        points=points,
        eligible_subtotal=eligible_subtotal,
    )
    reserved_points = _active_reserved_points(
        db,
        user_id=user_id,
        now=current_time,
        exclude_idempotency_key=idempotency_key,
    )
    available = max(
        _posted_loyalty_balance(db, user_id=user_id) - reserved_points,
        0,
    )
    if points > available:
        raise PromotionError(
            "insufficient_points",
            "Your available loyalty balance is not enough for this redemption.",
        )

    expiry = current_time + RESERVATION_LIFETIME
    if existing is None:
        reservation = LoyaltyRedemptionReservation(
            user_id=user_id,
            idempotency_key=idempotency_key,
            points=points,
            discount_amount=discount,
            eligible_subtotal=eligible_subtotal,
            status="reserved",
            reservation_expires_at=expiry,
        )
        db.add(reservation)
    else:
        existing.points = points
        existing.discount_amount = discount
        existing.eligible_subtotal = eligible_subtotal
        existing.status = "reserved"
        existing.order_id = None
        existing.reservation_expires_at = expiry
        existing.redeemed_at = None
        reservation = existing
    try:
        db.commit()
        db.refresh(reservation)
    except IntegrityError:
        db.rollback()
        concurrent = db.scalar(
            select(LoyaltyRedemptionReservation).where(
                LoyaltyRedemptionReservation.user_id == user_id,
                LoyaltyRedemptionReservation.idempotency_key == idempotency_key,
            )
        )
        if concurrent is None or concurrent.points != points:
            raise
        reservation = concurrent
    return reservation


def release_loyalty_redemption(
    db: Session,
    *,
    user_id: int,
    idempotency_key: str,
) -> None:
    _lock_loyalty_user(db, user_id=user_id)
    reservation = db.scalar(
        select(LoyaltyRedemptionReservation)
        .where(
            LoyaltyRedemptionReservation.user_id == user_id,
            LoyaltyRedemptionReservation.idempotency_key == idempotency_key,
            LoyaltyRedemptionReservation.status == "reserved",
        )
        .with_for_update()
    )
    if reservation is not None:
        reservation.status = "released"
        reservation.reservation_expires_at = None
        db.commit()


def finalize_loyalty_redemption(
    db: Session,
    *,
    user_id: int,
    idempotency_key: str,
    order_id: str,
) -> LoyaltyTransaction | None:
    """Post one immutable negative ledger entry with the confirmed order."""
    _lock_loyalty_user(db, user_id=user_id)
    reservation = db.scalar(
        select(LoyaltyRedemptionReservation)
        .where(
            LoyaltyRedemptionReservation.user_id == user_id,
            LoyaltyRedemptionReservation.idempotency_key == idempotency_key,
        )
        .with_for_update()
    )
    if reservation is None:
        raise PromotionError(
            "reservation_missing",
            "The loyalty reservation is missing from this confirmed checkout.",
        )
    reference = f"checkout-redeem:{idempotency_key}"
    if reservation.status == "redeemed":
        if reservation.order_id != order_id:
            raise PromotionError(
                "checkout_key_conflict",
                "This loyalty redemption is already attached to another order.",
            )
        existing_entry = db.scalar(
            select(LoyaltyTransaction).where(
                LoyaltyTransaction.user_id == user_id,
                LoyaltyTransaction.reference_key == reference,
            )
        )
        if existing_entry is None:
            raise PromotionError(
                "ledger_entry_missing",
                "The confirmed loyalty redemption is missing its ledger entry.",
            )
        return existing_entry
    if reservation.status != "reserved":
        raise PromotionError(
            "reservation_inactive",
            "The loyalty reservation is no longer active.",
        )
    order = db.scalar(
        select(OrderHistory).where(
            OrderHistory.user_id == user_id,
            OrderHistory.order_id == order_id,
        )
    )
    if order is None or order.status != "confirmed":
        raise PromotionError(
            "order_not_confirmed",
            "Loyalty points can be redeemed only for the confirmed checkout order.",
        )
    reservation.status = "redeemed"
    reservation.order_id = order_id
    reservation.reservation_expires_at = None
    reservation.redeemed_at = datetime.now(timezone.utc)
    entry = LoyaltyTransaction(
        user_id=user_id,
        order_id=order_id,
        reference_key=reference,
        transaction_type="redeem",
        points=-reservation.points,
        status="posted",
        eligible_spend=reservation.eligible_subtotal,
        description="Points redeemed at checkout.",
    )
    db.add(entry)
    db.flush()
    return entry


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _require_campaign_admin(principal: PromotionAdminPrincipal) -> None:
    if (
        not isinstance(principal, PromotionAdminPrincipal)
        or principal.user_id <= 0
        or PROMOTION_ADMIN_PERMISSION not in principal.permissions
    ):
        raise PromotionError(
            "forbidden",
            "Campaign management requires the promotion:manage permission.",
        )


def _validated_campaign_fields(values: dict[str, Any]) -> dict[str, Any]:
    code = normalize_coupon_code(values["code"])
    description = values["description"]
    if not isinstance(description, str) or not description.strip():
        raise PromotionError("invalid_campaign", "A promotion description is required.")
    description = description.strip()
    if len(description) > 5000:
        raise PromotionError("invalid_campaign", "The promotion description is too long.")

    promotion_type = values["promotion_type"]
    amount = money(values["amount"])
    if promotion_type not in {"percentage", "flat", "free_delivery"}:
        raise PromotionError("invalid_campaign", "The promotion type is not supported.")
    if promotion_type == "percentage" and not Decimal("0") < amount <= Decimal("100"):
        raise PromotionError("invalid_campaign", "Percentage discounts must be from 0.01 to 100.")
    if promotion_type == "flat" and amount <= 0:
        raise PromotionError("invalid_campaign", "Fixed discounts must be greater than zero.")
    if promotion_type == "free_delivery" and amount != 0:
        raise PromotionError("invalid_campaign", "Free-delivery promotions must have a zero amount.")

    owner_type = values["owner_type"]
    if owner_type not in {"platform", "restaurant"}:
        raise PromotionError("invalid_campaign", "Promotion scope must be platform or restaurant.")
    restaurant_subdomain = values.get("restaurant_subdomain")
    if owner_type == "platform":
        restaurant_subdomain = None
    elif (
        not isinstance(restaurant_subdomain, str)
        or not restaurant_subdomain.strip()
        or len(restaurant_subdomain.strip()) > 255
    ):
        raise PromotionError(
            "invalid_campaign",
            "Restaurant promotions require a valid restaurant subdomain.",
        )
    else:
        restaurant_subdomain = restaurant_subdomain.strip()

    minimum = money(values.get("min_order_value", 0))
    maximum = values.get("max_discount")
    if maximum is not None:
        maximum = money(maximum)
        if maximum <= 0:
            raise PromotionError("invalid_campaign", "Maximum discount must be greater than zero.")

    starts_at = values.get("starts_at")
    ends_at = values.get("ends_at")
    if starts_at is not None and not isinstance(starts_at, datetime):
        raise PromotionError("invalid_campaign", "Promotion start time is invalid.")
    if ends_at is not None and not isinstance(ends_at, datetime):
        raise PromotionError("invalid_campaign", "Promotion end time is invalid.")
    if starts_at is not None and ends_at is not None and _aware(ends_at) <= _aware(starts_at):
        raise PromotionError("invalid_campaign", "Promotion end time must follow its start time.")

    limits = {}
    for field in ("max_redemptions", "per_customer_limit"):
        limit = values.get(field)
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0
        ):
            raise PromotionError("invalid_campaign", f"{field} must be a positive whole number.")
        limits[field] = limit
    first_order_only = values.get("first_order_only", False)
    if not isinstance(first_order_only, bool):
        raise PromotionError("invalid_campaign", "First-order eligibility must be true or false.")
    is_active = values.get("is_active", False)
    if not isinstance(is_active, bool):
        raise PromotionError("invalid_campaign", "Campaign activation must be true or false.")
    if is_active and promotion_type == "free_delivery":
        raise PromotionError(
            "delivery_pricing_unavailable",
            "Free-delivery campaigns cannot be activated without a real delivery-fee calculation.",
        )

    return {
        "code": code,
        "description": description,
        "promotion_type": promotion_type,
        "amount": amount,
        "min_order_value": minimum,
        "max_discount": maximum,
        "owner_type": owner_type,
        "restaurant_subdomain": restaurant_subdomain,
        "starts_at": starts_at,
        "ends_at": ends_at,
        "max_redemptions": limits["max_redemptions"],
        "per_customer_limit": limits["per_customer_limit"],
        "first_order_only": first_order_only,
        "is_active": is_active,
    }


def create_promotion_campaign(
    db: Session,
    *,
    principal: PromotionAdminPrincipal,
    code: str,
    description: str,
    promotion_type: str,
    amount: Decimal | str | float,
    owner_type: str,
    restaurant_subdomain: str | None = None,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    min_order_value: Decimal | str | float = Decimal("0.00"),
    max_discount: Decimal | str | float | None = None,
    max_redemptions: int | None = None,
    per_customer_limit: int | None = None,
    first_order_only: bool = False,
    is_active: bool = False,
    commit: bool = True,
) -> Promotion:
    _require_campaign_admin(principal)
    values = _validated_campaign_fields({
        "code": code,
        "description": description,
        "promotion_type": promotion_type,
        "amount": amount,
        "owner_type": owner_type,
        "restaurant_subdomain": restaurant_subdomain,
        "starts_at": starts_at,
        "ends_at": ends_at,
        "min_order_value": min_order_value,
        "max_discount": max_discount,
        "max_redemptions": max_redemptions,
        "per_customer_limit": per_customer_limit,
        "first_order_only": first_order_only,
        "is_active": is_active,
    })
    promotion = Promotion(**values)
    db.add(promotion)
    if commit:
        db.commit()
    else:
        db.flush()
    db.refresh(promotion)
    return promotion


def update_promotion_campaign(
    db: Session,
    *,
    principal: PromotionAdminPrincipal,
    promotion_id: int,
    changes: dict[str, Any],
    commit: bool = True,
) -> Promotion:
    _require_campaign_admin(principal)
    if not changes or "is_active" in changes:
        raise PromotionError(
            "invalid_campaign",
            "Edit campaign fields separately from activation state.",
        )
    promotion = db.scalar(
        select(Promotion)
        .where(Promotion.id == promotion_id)
        .with_for_update()
    )
    if promotion is None:
        raise PromotionError("campaign_not_found", "The promotion campaign was not found.")
    allowed_fields = {
        "code",
        "description",
        "promotion_type",
        "amount",
        "owner_type",
        "restaurant_subdomain",
        "starts_at",
        "ends_at",
        "min_order_value",
        "max_discount",
        "max_redemptions",
        "per_customer_limit",
        "first_order_only",
    }
    if set(changes) - allowed_fields:
        raise PromotionError("invalid_campaign", "The campaign contains unsupported fields.")
    values = {
        field: getattr(promotion, field)
        for field in allowed_fields
    }
    values.update(changes)
    values["is_active"] = promotion.is_active
    for field, value in _validated_campaign_fields(values).items():
        setattr(promotion, field, value)
    if commit:
        db.commit()
    else:
        db.flush()
    db.refresh(promotion)
    return promotion


def set_promotion_active(
    db: Session,
    *,
    principal: PromotionAdminPrincipal,
    promotion_id: int,
    is_active: bool,
    commit: bool = True,
) -> Promotion:
    _require_campaign_admin(principal)
    if not isinstance(is_active, bool):
        raise PromotionError("invalid_campaign", "Campaign activation must be true or false.")
    promotion = db.scalar(
        select(Promotion)
        .where(Promotion.id == promotion_id)
        .with_for_update()
    )
    if promotion is None:
        raise PromotionError("campaign_not_found", "The promotion campaign was not found.")
    if is_active and promotion.promotion_type == "free_delivery":
        raise PromotionError(
            "delivery_pricing_unavailable",
            "Free-delivery campaigns cannot be activated without a real delivery-fee calculation.",
        )
    promotion.is_active = is_active
    if commit:
        db.commit()
    else:
        db.flush()
    db.refresh(promotion)
    return promotion


def _redemption_count(
    db: Session,
    *,
    promotion_id: int,
    user_id: int | None = None,
    now: datetime,
    exclude_idempotency_key: str | None = None,
    exclude_user_id: int | None = None,
) -> int:
    conditions = [
        PromotionRedemption.promotion_id == promotion_id,
        or_(
            PromotionRedemption.status == "redeemed",
            (
                (PromotionRedemption.status == "reserved")
                & (PromotionRedemption.reservation_expires_at > now)
            ),
        ),
    ]
    if user_id is not None:
        conditions.append(PromotionRedemption.user_id == user_id)
    if exclude_idempotency_key is not None:
        if exclude_user_id is None:
            conditions.append(
                PromotionRedemption.idempotency_key != exclude_idempotency_key
            )
        else:
            conditions.append(or_(
                PromotionRedemption.user_id != exclude_user_id,
                PromotionRedemption.idempotency_key != exclude_idempotency_key,
            ))
    return int(db.scalar(
        select(func.count()).select_from(PromotionRedemption).where(*conditions)
    ) or 0)


def _discount_for(promotion: Promotion, subtotal: Decimal) -> Decimal:
    if promotion.promotion_type == "percentage":
        percent = Decimal(str(promotion.amount))
        if percent <= 0 or percent > 100:
            raise PromotionError("invalid_promotion", "This coupon has invalid discount rules.")
        discount = (subtotal * percent / Decimal("100")).quantize(
            MONEY, rounding=ROUND_HALF_UP
        )
    elif promotion.promotion_type == "flat":
        discount = money(promotion.amount)
    elif promotion.promotion_type == "free_delivery":
        raise PromotionError(
            "delivery_pricing_unavailable",
            "Free-delivery offers cannot be applied because this checkout does not currently price delivery charges.",
        )
    else:
        raise PromotionError("invalid_promotion", "This coupon has invalid discount rules.")

    if promotion.max_discount is not None:
        discount = min(discount, money(promotion.max_discount))
    return min(discount, subtotal).quantize(MONEY, rounding=ROUND_HALF_UP)


def validate_promotion(
    db: Session,
    *,
    user_id: int,
    coupon_code: str,
    restaurant_subdomain: str,
    subtotal: Decimal | str | float,
    now: datetime | None = None,
    idempotency_key: str | None = None,
    lock: bool = False,
) -> tuple[Promotion, Decimal]:
    """Validate a coupon against current user, tenant, time, and order data."""
    normalized_code = normalize_coupon_code(coupon_code)
    order_subtotal = money(subtotal)
    current_time = now or datetime.now(timezone.utc)
    query = select(Promotion).where(Promotion.code == normalized_code)
    if lock:
        query = query.with_for_update()
    promotion = db.scalar(query)
    if promotion is None:
        raise PromotionError("invalid_code", "This coupon code is not valid.")
    if idempotency_key is not None:
        reservation_query = select(PromotionRedemption).where(
            PromotionRedemption.promotion_id == promotion.id,
            PromotionRedemption.user_id == user_id,
            PromotionRedemption.idempotency_key == idempotency_key,
            PromotionRedemption.status == "reserved",
            PromotionRedemption.reservation_expires_at > current_time,
        )
        if lock:
            reservation_query = reservation_query.with_for_update()
        reservation = db.scalar(reservation_query)
        if (
            reservation is not None
            and money(reservation.item_subtotal) == order_subtotal
        ):
            return promotion, money(reservation.discount_amount)
    if not promotion.is_active:
        raise PromotionError("inactive", "This coupon is not currently active.")
    if promotion.starts_at is not None and current_time < _aware(promotion.starts_at):
        raise PromotionError("not_yet_active", "This coupon is not active yet.")
    if promotion.ends_at is not None and current_time >= _aware(promotion.ends_at):
        raise PromotionError("expired", "This coupon has expired.")
    if (
        promotion.owner_type == "restaurant"
        and promotion.restaurant_subdomain != restaurant_subdomain
    ):
        raise PromotionError(
            "restaurant_not_eligible",
            "This coupon is not available at the selected restaurant.",
        )
    if order_subtotal < money(promotion.min_order_value):
        raise PromotionError(
            "minimum_not_met",
            f"Add items to reach the minimum order value of ₹{money(promotion.min_order_value):.2f}.",
        )
    if promotion.first_order_only and db.scalar(
        select(OrderHistory.id).where(
            OrderHistory.user_id == user_id,
            OrderHistory.status == "confirmed",
        ).limit(1)
    ) is not None:
        raise PromotionError(
            "customer_not_eligible",
            "This offer is only available before your first confirmed order.",
        )

    global_count = _redemption_count(
        db,
        promotion_id=promotion.id,
        now=current_time,
        exclude_idempotency_key=idempotency_key,
        exclude_user_id=user_id,
    )
    if promotion.max_redemptions is not None and global_count >= promotion.max_redemptions:
        raise PromotionError("usage_limit_exhausted", "This coupon has reached its redemption limit.")
    customer_count = _redemption_count(
        db,
        promotion_id=promotion.id,
        user_id=user_id,
        now=current_time,
        exclude_idempotency_key=idempotency_key,
    )
    if promotion.per_customer_limit is not None and customer_count >= promotion.per_customer_limit:
        raise PromotionError("already_redeemed", "You have already used this coupon the maximum number of times.")
    return promotion, _discount_for(promotion, order_subtotal)


def list_available_promotions(
    db: Session,
    *,
    restaurant_subdomain: str | None,
    user_id: int | None = None,
    now: datetime | None = None,
) -> list[Promotion]:
    current_time = now or datetime.now(timezone.utc)
    query = select(Promotion).where(
        Promotion.is_active.is_(True),
        or_(Promotion.starts_at.is_(None), Promotion.starts_at <= current_time),
        or_(Promotion.ends_at.is_(None), Promotion.ends_at > current_time),
        or_(
            Promotion.owner_type == "platform",
            Promotion.restaurant_subdomain == restaurant_subdomain,
        ),
    ).order_by(Promotion.ends_at.asc().nulls_last(), Promotion.id.asc())
    available = []
    for promotion in db.scalars(query):
        if promotion.promotion_type == "free_delivery":
            continue
        if (
            promotion.max_redemptions is not None
            and _redemption_count(
                db,
                promotion_id=promotion.id,
                now=current_time,
            ) >= promotion.max_redemptions
        ):
            continue
        if user_id is not None:
            if (
                promotion.per_customer_limit is not None
                and _redemption_count(
                    db,
                    promotion_id=promotion.id,
                    user_id=user_id,
                    now=current_time,
                ) >= promotion.per_customer_limit
            ):
                continue
            if promotion.first_order_only and db.scalar(
                select(OrderHistory.id).where(
                    OrderHistory.user_id == user_id,
                    OrderHistory.status == "confirmed",
                ).limit(1)
            ) is not None:
                continue
        available.append(promotion)
    return available


def reserve_promotion(
    db: Session,
    *,
    user_id: int,
    coupon_code: str,
    restaurant_subdomain: str,
    subtotal: Decimal | str | float,
    idempotency_key: str,
    now: datetime | None = None,
) -> tuple[Promotion, Decimal, PromotionRedemption]:
    current_time = now or datetime.now(timezone.utc)
    promotion, discount = validate_promotion(
        db,
        user_id=user_id,
        coupon_code=coupon_code,
        restaurant_subdomain=restaurant_subdomain,
        subtotal=subtotal,
        now=current_time,
        idempotency_key=idempotency_key,
        lock=True,
    )
    existing = db.scalar(
        select(PromotionRedemption)
        .where(
            PromotionRedemption.promotion_id == promotion.id,
            PromotionRedemption.user_id == user_id,
            PromotionRedemption.idempotency_key == idempotency_key,
        )
        .with_for_update()
    )
    if existing is not None and existing.status == "redeemed":
        return promotion, discount, existing
    expiry = current_time + RESERVATION_LIFETIME
    if existing is not None:
        existing.status = "reserved"
        existing.item_subtotal = money(subtotal)
        existing.discount_amount = discount
        existing.reservation_expires_at = expiry
        redemption = existing
    else:
        redemption = PromotionRedemption(
            promotion_id=promotion.id,
            user_id=user_id,
            idempotency_key=idempotency_key,
            item_subtotal=money(subtotal),
            discount_amount=discount,
            status="reserved",
            reservation_expires_at=expiry,
        )
        db.add(redemption)
    try:
        db.commit()
        db.refresh(redemption)
    except IntegrityError:
        db.rollback()
        redemption = db.scalar(
            select(PromotionRedemption).where(
                PromotionRedemption.promotion_id == promotion.id,
                PromotionRedemption.user_id == user_id,
                PromotionRedemption.idempotency_key == idempotency_key,
            )
        )
        if redemption is None:
            raise
    return promotion, discount, redemption


def release_promotion_reservation(
    db: Session,
    *,
    user_id: int,
    idempotency_key: str,
) -> None:
    redemption = db.scalar(
        select(PromotionRedemption)
        .where(
            PromotionRedemption.user_id == user_id,
            PromotionRedemption.idempotency_key == idempotency_key,
            PromotionRedemption.status == "reserved",
        )
        .with_for_update()
    )
    if redemption is not None:
        redemption.status = "released"
        redemption.reservation_expires_at = None
        db.commit()


def finalize_promotion_redemption(
    db: Session,
    *,
    user_id: int,
    idempotency_key: str,
    order_id: str,
) -> None:
    redemption = db.scalar(
        select(PromotionRedemption)
        .where(
            PromotionRedemption.user_id == user_id,
            PromotionRedemption.idempotency_key == idempotency_key,
        )
        .with_for_update()
    )
    if redemption is None:
        raise ValueError("Coupon reservation is missing from this confirmed checkout.")
    if redemption.status == "redeemed":
        if redemption.order_id != order_id:
            raise ValueError("Coupon redemption is already attached to another order.")
        return
    if redemption.status != "reserved":
        raise ValueError("Coupon reservation is no longer active.")
    redemption.status = "redeemed"
    redemption.order_id = order_id
    redemption.reservation_expires_at = None
    redemption.redeemed_at = datetime.now(timezone.utc)


def loyalty_summary(db: Session, *, user_id: int) -> dict[str, Any]:
    configuration = db.get(LoyaltyConfiguration, 1)
    current_time = datetime.now(timezone.utc)
    transactions = list(db.scalars(
        select(LoyaltyTransaction)
        .where(LoyaltyTransaction.user_id == user_id)
        .order_by(LoyaltyTransaction.created_at.desc(), LoyaltyTransaction.id.desc())
        .limit(50)
    ))
    posted_balance = _posted_loyalty_balance(db, user_id=user_id)
    reserved_points = _active_reserved_points(
        db,
        user_id=user_id,
        now=current_time,
    )
    lifetime_earned = int(db.scalar(
        select(func.coalesce(func.sum(LoyaltyTransaction.points), 0)).where(
            LoyaltyTransaction.user_id == user_id,
            LoyaltyTransaction.status == "posted",
            LoyaltyTransaction.transaction_type == "earn",
            LoyaltyTransaction.points > 0,
        )
    ) or 0)
    lifetime_redeemed = int(db.scalar(
        select(func.coalesce(func.sum(-LoyaltyTransaction.points), 0)).where(
            LoyaltyTransaction.user_id == user_id,
            LoyaltyTransaction.status == "posted",
            LoyaltyTransaction.transaction_type == "redeem",
            LoyaltyTransaction.points < 0,
        )
    ) or 0)
    return {
        "available_points": max(posted_balance - reserved_points, 0),
        "lifetime_earned_points": lifetime_earned,
        "lifetime_redeemed_points": lifetime_redeemed,
        "enabled": bool(configuration and configuration.is_enabled),
        "earning_configured": bool(
            configuration and configuration.earning_points_per_currency > 0
        ),
        "redemption_configured": bool(
            configuration
            and configuration.redemption_currency_per_point > 0
            and configuration.minimum_redemption_points > 0
            and configuration.max_redemption_points_per_order > 0
            and configuration.max_redemption_percent > 0
        ),
        "minimum_redemption_points": (
            configuration.minimum_redemption_points if configuration else 0
        ),
        "max_redemption_points_per_order": (
            configuration.max_redemption_points_per_order if configuration else 0
        ),
        "max_redemption_percent": (
            str(configuration.max_redemption_percent) if configuration else "0"
        ),
        "redemption_currency_per_point": (
            str(configuration.redemption_currency_per_point)
            if configuration else "0"
        ),
        "transactions": [
            {
                "id": transaction.id,
                "order_id": transaction.order_id,
                "type": transaction.transaction_type,
                "points": transaction.points,
                "status": transaction.status,
                "description": transaction.description,
                "created_at": transaction.created_at,
            }
            for transaction in transactions
        ],
    }


def award_completed_order_points(
    db: Session,
    *,
    user_id: int,
    order_id: str,
    order_status: str,
) -> LoyaltyTransaction | None:
    """Award points only when an authenticated order is completed/delivered."""
    if order_status not in {"completed", "delivered"}:
        return None
    _lock_loyalty_user(db, user_id=user_id)
    order = db.scalar(
        select(OrderHistory)
        .where(OrderHistory.user_id == user_id, OrderHistory.order_id == order_id)
        .with_for_update()
    )
    if order is None or order.status not in {"completed", "delivered"}:
        raise PromotionError(
            "order_not_eligible",
            "Loyalty points are only awarded for a verified completed or delivered order.",
        )
    configuration = db.get(LoyaltyConfiguration, 1)
    if not configuration or not configuration.is_enabled:
        return None
    spend = money(order.final_total)
    points = int(
        (spend * Decimal(str(configuration.earning_points_per_currency)))
        .quantize(Decimal("1"), rounding=ROUND_DOWN)
    )
    if points <= 0:
        return None
    reference = f"order-earn:{order_id}"
    existing = db.scalar(
        select(LoyaltyTransaction).where(
            LoyaltyTransaction.user_id == user_id,
            LoyaltyTransaction.reference_key == reference,
        )
    )
    if existing is not None:
        return existing
    entry = LoyaltyTransaction(
        user_id=user_id,
        order_id=order_id,
        reference_key=reference,
        transaction_type="earn",
        points=points,
        status="posted",
        eligible_spend=spend,
        description="Points earned for a completed order.",
    )
    db.add(entry)
    db.flush()
    return entry


def reverse_order_points(
    db: Session,
    *,
    user_id: int,
    order_id: str,
    lifecycle_status: str,
) -> LoyaltyTransaction | None:
    """Create one compensating ledger entry for a supported reversal event."""
    if lifecycle_status not in {"cancelled", "refunded"}:
        raise PromotionError("invalid_reversal", "Unsupported loyalty reversal event.")
    _lock_loyalty_user(db, user_id=user_id)
    order = db.scalar(
        select(OrderHistory)
        .where(OrderHistory.user_id == user_id, OrderHistory.order_id == order_id)
        .with_for_update()
    )
    if order is None or order.status != lifecycle_status:
        raise PromotionError(
            "order_not_eligible",
            "A loyalty reversal requires a verified cancellation or refund status.",
        )
    earned = db.scalar(
        select(LoyaltyTransaction)
        .where(
            LoyaltyTransaction.user_id == user_id,
            LoyaltyTransaction.order_id == order_id,
            LoyaltyTransaction.transaction_type == "earn",
            LoyaltyTransaction.status == "posted",
            LoyaltyTransaction.points > 0,
        )
        .with_for_update()
    )
    if earned is None:
        return None
    reference = f"order-reversal:{order_id}"
    existing = db.scalar(
        select(LoyaltyTransaction).where(
            LoyaltyTransaction.user_id == user_id,
            LoyaltyTransaction.reference_key == reference,
        )
    )
    if existing is not None:
        return existing
    entry = LoyaltyTransaction(
        user_id=user_id,
        order_id=order_id,
        reference_key=reference,
        transaction_type="reversal",
        points=-earned.points,
        status="posted",
        eligible_spend=earned.eligible_spend,
        description=f"Points reversed for a {lifecycle_status} order.",
    )
    db.add(entry)
    db.flush()
    return entry
