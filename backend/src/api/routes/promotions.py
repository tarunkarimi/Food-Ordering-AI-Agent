"""Authenticated customer APIs for offers and loyalty history."""

from decimal import Decimal
import re
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session

from src.agents.tools.cart import _fetch_menu_items
from src.api.dependencies import AuthenticatedSession, get_current_session
from src.api.routes.cart import _build_checkout_items
from src.db.database import get_db
from src.services.promotions import (
    PromotionError,
    list_available_promotions,
    loyalty_summary,
    quote_loyalty_redemption,
    validate_promotion,
)

router = APIRouter()


class CheckoutPricingPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    coupon_code: str | None = Field(default=None, min_length=1, max_length=64)
    loyalty_points: int | None = Field(default=None, strict=True, gt=0, le=100000000)

    @model_validator(mode="after")
    def require_adjustment(self):
        if self.coupon_code is None and self.loyalty_points is None:
            raise ValueError("Provide a coupon code or loyalty points to preview pricing.")
        return self


def _current_cart_subtotal(db: Session, *, user_id: int) -> tuple[Any, list[dict[str, Any]], Decimal]:
    from src.services.cart import get_cart

    cart = get_cart(db, user_id=user_id)
    if cart is None or not cart.items:
        raise HTTPException(status_code=400, detail="Add items to your cart before applying a coupon.")
    menu_items, menu_error = _fetch_menu_items({"subdomain": cart.subdomain})
    if menu_error:
        raise HTTPException(status_code=503, detail=menu_error)
    items = _build_checkout_items(cart, menu_items)
    subtotal = sum(
        Decimal(str(item["base_price"])) * int(item["quantity"])
        for item in items
    ).quantize(Decimal("0.01"))
    return cart, items, subtotal


@router.get("")
def get_available_offers(
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from src.services.cart import get_cart

    cart = get_cart(db, user_id=auth.user.id)
    promotions = list_available_promotions(
        db,
        restaurant_subdomain=cart.subdomain if cart is not None else None,
        user_id=auth.user.id,
    )
    return {
        "offers": [
            {
                "code": promotion.code,
                "description": promotion.description,
                "type": promotion.promotion_type,
                "amount": str(promotion.amount),
                "minimum_order_value": str(promotion.min_order_value),
                "maximum_discount": (
                    str(promotion.max_discount)
                    if promotion.max_discount is not None
                    else None
                ),
                "restaurant_subdomain": promotion.restaurant_subdomain,
                "starts_at": promotion.starts_at,
                "expires_at": promotion.ends_at,
                "first_order_only": promotion.first_order_only,
            }
            for promotion in promotions
        ]
    }


@router.post("/validate")
def validate_coupon(
    request: CheckoutPricingPreviewRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if idempotency_key is not None and not re.fullmatch(
        r"[A-Za-z0-9._:-]{8,128}", idempotency_key
    ):
        raise HTTPException(status_code=400, detail="The checkout idempotency key is invalid.")
    cart, _items, subtotal = _current_cart_subtotal(db, user_id=auth.user.id)
    coupon_discount = Decimal("0.00")
    normalized_coupon = None
    description = None
    try:
        if request.coupon_code:
            promotion, coupon_discount = validate_promotion(
                db,
                user_id=auth.user.id,
                coupon_code=request.coupon_code,
                restaurant_subdomain=cart.subdomain,
                subtotal=subtotal,
                idempotency_key=idempotency_key,
            )
            normalized_coupon = promotion.code
            description = promotion.description
        eligible_subtotal = (subtotal - coupon_discount).quantize(Decimal("0.01"))
        loyalty_discount = Decimal("0.00")
        if request.loyalty_points is not None:
            loyalty_discount = quote_loyalty_redemption(
                db,
                user_id=auth.user.id,
                points=request.loyalty_points,
                eligible_subtotal=eligible_subtotal,
                idempotency_key=idempotency_key,
            )
    except PromotionError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    return {
        "coupon_code": normalized_coupon,
        "description": description,
        "price_breakdown": {
            "item_subtotal": str(subtotal),
            "eligible_subtotal": str(eligible_subtotal),
            "promotion_discount": str(coupon_discount),
            "loyalty_discount": str(loyalty_discount),
            "loyalty_points_redeemed": request.loyalty_points or 0,
            "final_total": str(max(eligible_subtotal - loyalty_discount, Decimal("0.00"))),
            "currency": "INR",
        },
    }


@router.get("/loyalty")
def get_loyalty_account(
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return loyalty_summary(db, user_id=auth.user.id)
