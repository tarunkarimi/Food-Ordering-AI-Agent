"""Read-only FoodAI tools for verified offers and loyalty information."""

from decimal import Decimal
from typing import Annotated, Any

from fastapi import HTTPException
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from src.agents.state import OrderState
from src.agents.tools.cart import _fetch_menu_items
from src.api.routes.cart import _build_checkout_items
from src.db.database import SessionLocal
from src.services.cart import get_cart
from src.services.promotions import (
    PromotionError,
    list_available_promotions,
    loyalty_summary,
    validate_promotion,
)


@tool
def get_available_offers(
    state: Annotated[OrderState, InjectedState],
) -> dict[str, Any]:
    """List current backend-configured coupon offers for this signed-in user.

    Only report codes and conditions returned by this tool. This is read-only;
    it never applies a coupon or changes checkout pricing.
    """
    user_id = state.get("user_id")
    if user_id is None:
        return {"message": "Please sign in to view offers for your account."}
    with SessionLocal() as db:
        cart = get_cart(db, user_id=user_id)
        subdomain = cart.subdomain if cart is not None else state.get("subdomain")
        offers = list_available_promotions(
            db,
            restaurant_subdomain=subdomain,
            user_id=user_id,
        )
        return {
            "offers": [
                {
                    "code": offer.code,
                    "description": offer.description,
                    "type": offer.promotion_type,
                    "minimum_order_value": str(offer.min_order_value),
                    "maximum_discount": (
                        str(offer.max_discount)
                        if offer.max_discount is not None
                        else None
                    ),
                    "expires_at": offer.ends_at.isoformat() if offer.ends_at else None,
                }
                for offer in offers
            ],
            "note": "Offers are not applied by this tool. Apply a coupon in the cart and review the server-calculated total.",
        }


@tool
def check_coupon_eligibility(
    state: Annotated[OrderState, InjectedState],
    coupon_code: str,
) -> dict[str, Any]:
    """Check a customer-entered coupon against their saved cart and live menu.

    This tool returns a backend-calculated preview only. It never applies the
    coupon or changes an order; the cart and checkout revalidate it.
    """
    user_id = state.get("user_id")
    if user_id is None:
        return {"message": "Please sign in to check coupon eligibility."}
    with SessionLocal() as db:
        cart = get_cart(db, user_id=user_id)
        if cart is None or not cart.items:
            return {"eligible": False, "message": "Add menu items to your cart first."}
        menu_items, menu_error = _fetch_menu_items({"subdomain": cart.subdomain})
        if menu_error:
            return {"eligible": False, "message": menu_error}
        try:
            order_items = _build_checkout_items(cart, menu_items)
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, str) else "The current cart could not be validated."
            return {"eligible": False, "message": detail}
        subtotal = sum(
            Decimal(str(item["base_price"])) * int(item["quantity"])
            for item in order_items
        ).quantize(Decimal("0.01"))
        try:
            promotion, discount = validate_promotion(
                db,
                user_id=user_id,
                coupon_code=coupon_code,
                restaurant_subdomain=cart.subdomain,
                subtotal=subtotal,
            )
        except PromotionError as exc:
            return {"eligible": False, "code": exc.code, "message": exc.message}
        return {
            "eligible": True,
            "coupon_code": promotion.code,
            "description": promotion.description,
            "item_subtotal": str(subtotal),
            "discount": str(discount),
            "estimated_total": str(subtotal - discount),
            "note": "This is a preview only. Apply the coupon in your cart; checkout will validate current menu prices and usage limits again.",
        }


@tool
def get_loyalty_balance(
    state: Annotated[OrderState, InjectedState],
) -> dict[str, Any]:
    """Read the signed-in customer's backend loyalty points and recent ledger."""
    user_id = state.get("user_id")
    if user_id is None:
        return {"message": "Please sign in to view your loyalty points."}
    with SessionLocal() as db:
        return loyalty_summary(db, user_id=user_id)
