import logging
import hmac
import json
from math import isfinite
import math
import os
import re
import time
from uuid import uuid4
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import text
from order_storage import (
    IdempotencyConflict,
    InsufficientInventory,
    OrderRepository,
    OrderStorageUnavailable,
    get_order_repository,
    request_fingerprint,
)
from delivery_address import DeliveryAddress
from catalog_storage import PostgresCatalogRepository, get_catalog_repository
from catalog_visibility import (
    customer_discovery_allowed,
    demo_access_denied_detail,
    filter_customer_discovery_rows,
)
from financial_storage import PaymentAttempt, PaymentRefund
from payment_provider import PaymentProviderError
from payment_service import (
    add_delivery_earning,
    create_payment_attempt,
    create_refund,
    create_settlement,
    financial_report,
    get_payment_summary,
    mark_settlement_paid,
    process_webhook,
    simulate_test_payment,
    verify_customer_payment,
)


# ------------------------------------------------------------------
# Logging
# ------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)

# Local runs load this service's ignored .env file. Deployment and container
# environment variables take precedence so secret-manager injection is stable.
load_dotenv(Path(__file__).with_name(".env"), override=False)


def _log_order_event(event: str, *, level: int = logging.INFO, **fields: Any) -> None:
    """Write compact structured lifecycle events without keys or user data."""
    logger.log(
        level,
        json.dumps({"event": event, **fields}, separators=(",", ":"), default=str),
    )


# ------------------------------------------------------------------
# Application configuration
# ------------------------------------------------------------------

PORT = int(os.getenv("PORT", "8000"))
APP_ENV = os.getenv("APP_ENV", "development").strip().casefold()
MENU_SERVICE_API_KEY = os.getenv("MENU_SERVICE_API_KEY", "").strip()
if len(MENU_SERVICE_API_KEY) < 32:
    logger.warning(
        "MENU_SERVICE_API_KEY is missing or shorter than 32 characters; "
        "protected order endpoints will return 503. Configure it in "
        "menu-backend/.env or the process environment."
    )
if not os.getenv("MENU_DATABASE_URL", "").strip():
    logger.warning(
        "MENU_DATABASE_URL is not configured; order persistence and storage "
        "readiness will return 503."
    )


def validate_runtime_configuration() -> None:
    """Fail closed for incomplete production configuration without echoing values."""
    if APP_ENV not in {"development", "test", "production"}:
        raise RuntimeError("APP_ENV must be development, test, or production")
    if APP_ENV != "production":
        return
    database = urlparse(os.getenv("MENU_DATABASE_URL", "").strip())
    origins = [value.strip() for value in os.getenv("FRONTEND_ORIGINS", "").split(",") if value.strip()]
    if (len(MENU_SERVICE_API_KEY) < 32
            or MENU_SERVICE_API_KEY.casefold() in {"changeme", "change-me", "replace-me"}):
        raise RuntimeError("MENU_SERVICE_API_KEY must be configured for production")
    if (database.scheme not in {"postgres", "postgresql", "postgresql+psycopg"}
            or not database.hostname or not database.username or not database.password):
        raise RuntimeError("MENU_DATABASE_URL must be a PostgreSQL URL in production")
    if database.hostname in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("MENU_DATABASE_URL must not target a local database in production")
    if parse_qs(database.query).get("sslmode", [""])[0].casefold() not in {"require", "verify-ca", "verify-full"}:
        raise RuntimeError("MENU_DATABASE_URL must require TLS in production")
    if not origins or any(
        urlparse(origin).scheme != "https"
        or not urlparse(origin).hostname
        or urlparse(origin).username
        or urlparse(origin).password
        or urlparse(origin).path not in {"", "/"}
        or urlparse(origin).query
        or urlparse(origin).fragment
        or "*" in origin
        for origin in origins
    ):
        raise RuntimeError("FRONTEND_ORIGINS must contain HTTPS origins in production")
    if (os.getenv("PAYMENT_PROVIDER", "razorpay").strip().casefold() != "razorpay"
            or os.getenv("PAYMENT_MODE", "").strip().casefold() != "test"
            or not os.getenv("RAZORPAY_KEY_ID", "").strip().startswith("rzp_test_")
            or not os.getenv("RAZORPAY_KEY_SECRET", "").strip()
            or not os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()):
        raise RuntimeError("Production payment configuration must use complete Razorpay sandbox credentials")
    try:
        commission = Decimal(os.getenv("PLATFORM_COMMISSION_RATE", "0.10"))
        delivery_earning = Decimal(os.getenv("DELIVERY_PARTNER_EARNING_INR", "35.00"))
    except Exception:
        raise RuntimeError("Financial configuration values are invalid") from None
    if not commission.is_finite() or not Decimal("0") <= commission <= Decimal("1") or not delivery_earning.is_finite() or delivery_earning < 0:
        raise RuntimeError("Financial configuration values are outside supported ranges")


# ------------------------------------------------------------------
# Application
# ------------------------------------------------------------------

@asynccontextmanager
async def application_lifespan(_app: FastAPI):
    validate_runtime_configuration()
    yield


app = FastAPI(
    title="Food Ordering Menu Backend",
    description="Menu and order service for the Food Ordering AI Agent",
    version="1.0.0",
    lifespan=application_lifespan,
)


@app.middleware("http")
async def request_correlation(request, call_next):
    started = time.monotonic()
    supplied = request.headers.get("x-request-id", "")
    request_id = supplied if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", supplied) else uuid4().hex
    request.state.request_id = request_id
    try:
        response = await call_next(request)
    except Exception as error:
        _log_order_event(
            "http_request_failed",
            level=logging.ERROR,
            request_id=request_id,
            method=request.method,
            error_type=type(error).__name__,
            duration_ms=round((time.monotonic() - started) * 1000),
        )
        raise
    response.headers["X-Request-ID"] = request_id
    _log_order_event(
        "http_request_completed",
        request_id=request_id,
        method=request.method,
        status_code=response.status_code,
        duration_ms=round((time.monotonic() - started) * 1000),
    )
    return response


# Allow the deployed frontend and local development frontend to call this API.
# Render can override FRONTEND_ORIGINS with a comma-separated list.
FRONTEND_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "FRONTEND_ORIGINS",
        "http://localhost:5173,https://food-ordering-frontend-odsb.onrender.com",
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=FRONTEND_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ------------------------------------------------------------------
# Menu data
# ------------------------------------------------------------------

def _catalog_item(category: str, title: str, price: float, vegetarian: bool, *, spicy: bool = False, popular: bool = False, description: str | None = None) -> dict[str, Any]:
    """Build a stable, backwards-compatible menu item from the restaurant catalog."""
    import re

    slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")
    tags = []
    if popular:
        tags.append("POPULAR")
    if spicy:
        tags.append("SPICY")
    descriptions = {
        "Soups": "A warming bowl of {dish}, freshly simmered and finished with herbs.",
        "Vegetarian Starters": "A freshly prepared {dish} with crisp edges and a savoury house seasoning.",
        "Non-Vegetarian Starters": "A freshly cooked {dish}, seasoned with the kitchen's aromatic spice blend.",
        "Tandoor and Grilled": "A smoky, tandoor-finished {dish} served hot from the grill.",
        "Indian Vegetarian Mains": "A hearty {dish}, cooked with aromatic spices and a rich house-style gravy.",
        "Indian Non-Vegetarian Mains": "A slow-simmered {dish} with warming spices and a generous, savoury sauce.",
        "Dal and Lentils": "Comforting lentils finished with spices and served fresh from the kitchen.",
        "Biryani": "Fragrant basmati rice layered with {dish} spices and served piping hot.",
        "Rice and Pulao": "Fluffy, aromatic rice prepared fresh to pair with your favourite curry.",
        "Chinese and Indo-Chinese": "A wok-tossed {dish} with a savoury Indo-Chinese sauce.",
        "Breads and Rotis": "Freshly baked {dish}, ideal alongside curries and house-made chutneys.",
        "Salads and Accompaniments": "A fresh side of {dish}, prepared to complement the main course.",
        "Burgers, Sandwiches and Wraps": "A cafe-style {dish} layered with fresh fillings and house sauce.",
        "Pizza and Pasta": "A freshly prepared {dish} with a generous finish from the kitchen.",
        "Breakfast": "A satisfying breakfast serving of {dish}, prepared fresh to order.",
        "Kids Menu": "A smaller, child-friendly serving of {dish}, freshly prepared.",
        "Desserts": "A sweet finish with {dish}, made for sharing or enjoying on your own.",
        "Beverages": "A freshly prepared {dish}, served just the way you like it.",
    }
    labels = ["VEG" if vegetarian else "NON-VEG", "SPICY" if spicy else "MILD"]
    if popular:
        labels.append("POPULAR")
    return {
        "id": f"dish-{slug}",
        "title": title,
        "category": category,
        "description": description or descriptions.get(category, "Freshly prepared {dish} with the restaurant's signature seasoning.").format(dish=title),
        "base_price": float(price),
        "variations": [],
        "is_vegetarian": vegetarian,
        "is_spicy": spicy,
        "spice_level": "medium" if spicy else "mild",
        "labels": labels,
        "tags": tags,
        "available": True,
    }


_EXPANDED_MENU = [
    # Each tuple is title, INR price, vegetarian, spicy, popular.
    ("Soups", [
        ("Tomato Soup", 125, True, False, True), ("Sweet Corn Soup", 135, True, False, False),
        ("Hot and Sour Soup", 145, True, True, False), ("Vegetable Manchow Soup", 145, True, True, False),
        ("Lemon Coriander Soup", 140, True, False, False), ("Cream of Mushroom Soup", 165, True, False, False),
        ("Chicken Clear Soup", 160, False, False, False), ("Chicken Hot and Sour Soup", 175, False, True, False),
        ("Chicken Manchow Soup", 175, False, True, False),
    ]),
    ("Vegetarian Starters", [
        ("Paneer Tikka", 245, True, True, True), ("Achari Paneer Tikka", 255, True, True, False),
        ("Malai Paneer Tikka", 265, True, False, False), ("Hara Bhara Kebab", 195, True, False, False),
        ("Crispy Chilli Baby Corn", 205, True, True, False), ("Tandoori Mushroom", 225, True, True, False),
        ("Crispy Corn Pepper Fry", 195, True, True, False), ("Crispy Corn", 185, True, True, False),
        ("Chilli Potato", 185, True, True, False),
        ("Veg Spring Rolls", 175, True, False, False), ("Dahi Ke Kebab", 215, True, False, False),
    ]),
    ("Non-Vegetarian Starters", [
        ("Chicken Tikka", 275, False, True, True), ("Chicken Seekh Kebab", 285, False, True, False),
        ("Tandoori Chicken Half", 310, False, True, True), ("Chicken Wings", 265, False, True, False),
        ("Chicken Chilli Dry", 255, False, True, False), ("Fish Amritsari", 315, False, True, False),
        ("Fish Tikka", 335, False, True, False), ("Crispy Prawns", 365, False, True, False),
        ("Chicken Pepper Fry", 275, False, True, False),
    ]),
    ("Tandoor and Grilled", [
        ("Paneer Tikka Platter", 295, True, True, False), ("Mushroom Tikka", 245, True, True, False),
        ("Tandoori Vegetables", 235, True, False, False), ("Chicken Malai Tikka", 315, False, False, False),
        ("Hariyali Chicken Tikka", 305, False, True, False), ("Mutton Seekh Kebab", 345, False, True, False),
        ("Tandoori Chicken Full", 545, False, True, True), ("Tandoori Fish Tikka", 365, False, True, False),
    ]),
    ("Indian Vegetarian Mains", [
        ("Kadai Paneer", 235, True, True, True), ("Paneer Tikka Masala", 255, True, True, False),
        ("Palak Paneer", 225, True, False, False), ("Matar Paneer", 215, True, False, False),
        ("Shahi Paneer", 245, True, False, False), ("Malai Kofta", 235, True, False, False),
        ("Vegetable Korma", 215, True, False, False), ("Veg Jalfrezi", 205, True, True, False),
        ("Aloo Gobi Masala", 185, True, False, False), ("Mushroom Masala", 215, True, True, False),
        ("Chole Masala", 175, True, True, True), ("Rajma Masala", 175, True, False, False),
    ]),
    ("Indian Non-Vegetarian Mains", [
        ("Butter Chicken", 285, False, False, True), ("Chicken Tikka Masala", 295, False, True, False),
        ("Kadai Chicken", 285, False, True, False), ("Chicken Curry", 255, False, True, True),
        ("Chicken Handi", 305, False, True, False), ("Chicken Do Pyaza", 275, False, True, False),
        ("Chicken Korma", 295, False, False, False), ("Chicken Saag", 285, False, False, False),
        ("Chicken Lababdar", 305, False, True, False), ("Mutton Rogan Josh", 365, False, True, False),
        ("Mutton Curry", 345, False, True, False), ("Mutton Bhuna", 365, False, True, False),
        ("Mutton Korma", 375, False, False, False), ("Egg Curry", 195, False, True, False),
    ]),
    ("Dal and Lentils", [
        ("Dal Makhani", 195, True, False, True), ("Dal Tadka", 155, True, True, True),
        ("Dal Fry", 145, True, False, False), ("Dal Palak", 165, True, False, False),
        ("Dal Panchmel", 185, True, False, False), ("Chana Masala", 175, True, True, False),
        ("Lahsuni Dal", 165, True, False, False), ("Panchratna Dal", 175, True, False, False),
    ]),
    ("Biryani", [
        ("Chicken Dum Biryani", 245, False, True, True), ("Chicken Boneless Biryani", 265, False, True, False),
        ("Hyderabadi Chicken Biryani", 275, False, True, True), ("Mutton Biryani", 325, False, True, False),
        ("Veg Dum Biryani", 195, True, True, True), ("Paneer Biryani", 225, True, True, False),
        ("Egg Biryani", 205, False, True, False), ("Prawn Biryani", 345, False, True, False),
        ("Chicken Biryani Raita", 260, False, True, False),
    ]),
    ("Rice and Pulao", [
        ("Steamed Basmati Rice", 110, True, False, False), ("Jeera Rice", 135, True, False, True),
        ("Ghee Rice", 155, True, False, False), ("Lemon Rice", 145, True, False, False),
        ("Vegetable Pulao", 165, True, False, False), ("Peas Pulao", 155, True, False, False),
        ("Kashmiri Pulao", 195, True, False, False), ("Saffron Peas Pulao", 185, True, False, False),
        ("Chicken Fried Rice", 195, False, True, False), ("Egg Fried Rice", 175, False, False, False),
    ]),
    ("Chinese and Indo-Chinese", [
        ("Veg Manchurian", 185, True, True, True), ("Chilli Paneer", 225, True, True, False),
        ("Chilli Mushroom", 215, True, True, False), ("Honey Chilli Potato", 195, True, True, False),
        ("Hakka Noodles", 175, True, False, True), ("Chilli Garlic Noodles", 185, True, True, False),
        ("Schezwan Noodles", 195, True, True, False), ("Chilli Chicken", 245, False, True, True),
        ("Chicken Manchurian", 255, False, True, False), ("Chicken Schezwan", 255, False, True, False),
        ("Chicken Hakka Noodles", 215, False, True, False),
    ]),
    ("Breads and Rotis", [
        ("Tandoori Roti", 35, True, False, True), ("Butter Roti", 45, True, False, False),
        ("Plain Naan", 55, True, False, False), ("Butter Naan", 65, True, False, True),
        ("Garlic Naan", 75, True, False, True), ("Cheese Naan", 105, True, False, False),
        ("Laccha Paratha", 65, True, False, False), ("Pudina Paratha", 65, True, False, False),
        ("Aloo Paratha", 85, True, False, False), ("Paneer Paratha", 105, True, False, False),
        ("Amritsari Kulcha", 95, True, False, False), ("Missi Roti", 55, True, False, False),
    ]),
    ("Salads and Accompaniments", [
        ("Green Salad", 95, True, False, False), ("Garden Salad", 125, True, False, False),
        ("Onion Salad", 55, True, False, False), ("Kachumber Salad", 85, True, False, False),
        ("Russian Salad", 145, True, False, False), ("Roasted Papad", 35, True, False, False),
        ("Masala Papad", 65, True, False, False), ("Mixed Pickle", 30, True, True, False),
        ("Mint Chutney", 35, True, False, False), ("Boondi Raita", 85, True, False, True),
        ("Cucumber Raita", 85, True, False, False), ("Mixed Raita", 95, True, False, False),
        ("Pineapple Raita", 105, True, False, False),
        ("Plain Curd", 55, True, False, False),
    ]),
    ("Burgers, Sandwiches and Wraps", [
        ("Classic Veg Burger", 145, True, False, True), ("Paneer Tikka Burger", 185, True, True, False),
        ("Crispy Chicken Burger", 195, False, True, True), ("Grilled Chicken Sandwich", 185, False, False, False),
        ("Club Sandwich", 215, False, False, False), ("Garden Veg Sandwich", 135, True, False, False),
        ("Paneer Kathi Roll", 175, True, True, False), ("Chicken Kathi Roll", 195, False, True, False),
        ("Mushroom Cheese Sandwich", 165, True, False, False),
    ]),
    ("Pizza and Pasta", [
        ("Margherita Pizza", 225, True, False, True), ("Farmhouse Pizza", 295, True, False, False),
        ("Paneer Tikka Pizza", 285, True, True, False), ("Mushroom Pizza", 265, True, False, False),
        ("Chicken Tikka Pizza", 325, False, True, True), ("Alfredo Veg Pasta", 235, True, False, False),
        ("Arrabbiata Pasta", 225, True, True, False), ("Pink Sauce Pasta", 245, True, False, False),
        ("Creamy Mushroom Pasta", 255, True, False, False), ("Chicken Pasta", 285, False, False, False),
    ]),
    ("Breakfast", [
        ("Idli Sambar", 85, True, False, True), ("Medu Vada", 95, True, False, False),
        ("Rava Masala Dosa", 145, True, False, True), ("Mysore Masala Dosa", 135, True, True, False),
        ("Onion Uttapam", 115, True, False, False), ("Poha", 85, True, False, False),
        ("Vegetable Upma", 85, True, False, False), ("Chole Bhature", 155, True, True, True),
        ("Masala Omelette", 115, False, True, False), ("Butter Toast", 65, True, False, False),
        ("Banana Pancakes", 145, True, False, False), ("Belgian Waffles", 165, True, False, False),
    ]),
    ("Kids Menu", [
        ("Mini Margherita Pizza", 145, True, False, False), ("Classic French Fries", 95, True, False, True),
        ("Chicken Nuggets", 155, False, False, False), ("Mini Veg Burger", 115, True, False, False),
        ("Cheese Toastie", 125, True, False, False), ("Creamy Kids Pasta", 145, True, False, False),
        ("Kids Mini Meal", 185, True, False, False), ("Mini Chicken Meal", 205, False, False, False),
    ]),
    ("Desserts", [
        ("Gulab Jamun", 85, True, False, True), ("Rasmalai", 105, True, False, False),
        ("Gajar Halwa", 115, True, False, False), ("Rice Kheer", 95, True, False, False),
        ("Chocolate Brownie", 135, True, False, True), ("Brownie with Ice Cream", 175, True, False, False),
        ("Baked Cheesecake", 195, True, False, False), ("Vanilla Ice Cream", 85, True, False, False),
        ("Mango Kulfi", 95, True, False, False), ("Rasmalai Kulfi", 105, True, False, False),
    ]),
    ("Beverages", [
        ("Masala Chai", 45, True, False, True), ("Ginger Tea", 40, True, False, False),
        ("Filter Coffee", 65, True, False, True), ("Cappuccino", 115, True, False, False),
        ("Espresso", 85, True, False, False), ("Hot Chocolate", 125, True, False, False),
        ("Cold Coffee", 125, True, False, True), ("Iced Coffee", 135, True, False, False),
        ("Fresh Lime Soda", 75, True, False, False),
        ("Classic Lemonade", 75, True, False, False), ("Mango Milkshake", 145, True, False, False),
        ("Sweet Lassi", 85, True, False, True), ("Mango Lassi", 115, True, False, False),
        ("Berry Smoothie", 155, True, False, False), ("Virgin Mint Mojito", 125, True, False, False),
        ("Packaged Soft Drink", 55, True, False, False),
    ]),
]


def _expanded_menu_items() -> list[dict[str, Any]]:
    return [
        _catalog_item(category, title, price, vegetarian, spicy=spicy, popular=popular)
        for category, dishes in _EXPANDED_MENU
        for title, price, vegetarian, spicy, popular in dishes
    ]


MENUS = {
    "test": {
        "restaurant_name": "Test Restaurant",
        "items": [
            {
                "id": "item-001",
                "title": "Chicken Biryani",
                "category": "Biryani",
                "description": "Aromatic basmati rice with spicy chicken.",
                "base_price": 220.0,
                "is_vegetarian": False,
                "is_spicy": True,
                "spice_level": "medium",
                "labels": ["NON-VEG", "SPICY", "POPULAR"],
                "tags": ["POPULAR"],
                "available": True,
                "variations": [
                    {
                        "id": "regular",
                        "name": "Regular",
                        "price": "220",
                    },
                    {
                        "id": "large",
                        "name": "Large",
                        "price": "280",
                    },
                ],
            },
            {
                "id": "item-002",
                "title": "Paneer Butter Masala",
                "category": "Indian Vegetarian Mains",
                "description": "Paneer cooked in a rich tomato and butter gravy.",
                "base_price": 180.0,
                "is_vegetarian": True,
                "is_spicy": False,
                "spice_level": "mild",
                "labels": ["VEG", "MILD", "POPULAR"],
                "tags": ["POPULAR"],
                "available": True,
                "variations": [
                    {
                        "id": "regular",
                        "name": "Regular",
                        "price": "180",
                    },
                    {
                        "id": "large",
                        "name": "Large",
                        "price": "230",
                    },
                ],
            },
            {
                "id": "item-003",
                "title": "Masala Dosa",
                "category": "Breakfast",
                "description": "Crispy dosa served with potato masala.",
                "base_price": 100.0,
                "is_vegetarian": True,
                "is_spicy": False,
                "spice_level": "mild",
                "labels": ["VEG", "MILD", "POPULAR"],
                "tags": ["POPULAR"],
                "available": True,
                "variations": [],
            },
            {
                "id": "item-004",
                "title": "Veg Fried Rice",
                "category": "Rice and Pulao",
                "description": "Indo-Chinese fried rice with fresh vegetables.",
                "base_price": 140.0,
                "is_vegetarian": True,
                "is_spicy": False,
                "spice_level": "mild",
                "labels": ["VEG", "MILD"],
                "tags": [],
                "available": True,
                "variations": [
                    {
                        "id": "regular",
                        "name": "Regular",
                        "price": "140",
                    },
                    {
                        "id": "large",
                        "name": "Large",
                        "price": "190",
                    },
                ],
            },
            {
                "id": "item-005",
                "title": "Chicken 65",
                "category": "Non-Vegetarian Starters",
                "description": "Crispy spicy fried chicken.",
                "base_price": 200.0,
                "is_vegetarian": False,
                "is_spicy": True,
                "spice_level": "medium",
                "labels": ["NON-VEG", "SPICY", "POPULAR"],
                "tags": ["POPULAR"],
                "available": True,
                "variations": [],
            },
        ] + _expanded_menu_items(),
    }
}


# ------------------------------------------------------------------
# Request models
# ------------------------------------------------------------------

class OrderItemRequest(BaseModel):
    item_id: str
    title: str
    quantity: int = Field(gt=0)
    base_price: float
    variation: Optional[Any] = None


class PricingAdjustment(BaseModel):
    coupon_code: str | None = Field(default=None, min_length=3, max_length=64)
    discount_amount: Decimal = Field(
        default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=2
    )
    loyalty_discount_amount: Decimal = Field(
        default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=2
    )
    loyalty_points_redeemed: int = Field(default=0, strict=True, ge=0)

    @model_validator(mode="after")
    def validate_adjustments(self):
        if (self.coupon_code is None) != (self.discount_amount == 0):
            raise ValueError("Coupon code and coupon discount must be provided together.")
        if (self.loyalty_points_redeemed == 0) != (
            self.loyalty_discount_amount == 0
        ):
            raise ValueError(
                "Loyalty points and loyalty discount must be provided together."
            )
        if self.coupon_code is None and self.loyalty_points_redeemed == 0:
            raise ValueError("At least one pricing adjustment must be provided.")
        return self


class OrderRequest(BaseModel):
    restaurant_name: str
    subdomain: str
    user_id: str = Field(min_length=1, max_length=128)
    items: list[OrderItemRequest] = Field(min_length=1)
    delivery_address: DeliveryAddress
    pricing_adjustment: PricingAdjustment | None = None
    substitution_preference: Literal["allow", "ask_customer", "reject"] = "ask_customer"
    substitution_notes: str | None = Field(default=None, max_length=500)
    payment_method: Literal["online", "cash_on_delivery"] = "cash_on_delivery"


class OrderLifecycleRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    subdomain: str = Field(min_length=1, max_length=255)
    expected_status: str = Field(min_length=1, max_length=32)
    target_status: str = Field(min_length=1, max_length=32)
    actor_user_id: str = Field(min_length=1, max_length=128)
    actor_role: Literal["customer", "restaurant_partner", "delivery_partner", "administrator"]


class SubstitutionProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: str = Field(min_length=1, max_length=128)
    actor_user_id: str = Field(min_length=1, max_length=128)
    actor_role: Literal["restaurant_partner"] = "restaurant_partner"
    substitute_item_id: str = Field(min_length=1, max_length=255)
    quantity: int = Field(gt=0)
    note: str | None = Field(default=None, max_length=500)


class SubstitutionDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: str = Field(min_length=1, max_length=128)
    approved: bool
    note: str | None = Field(default=None, max_length=500)


class PaymentStartRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    idempotency_key: str = Field(min_length=8, max_length=128)


class PaymentVerifyRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    provider_order_id: str = Field(min_length=1, max_length=128)
    payment_id: str = Field(min_length=1, max_length=128)
    signature: str = Field(min_length=32, max_length=256)


class PaymentTestResultRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    success: bool


class RefundRequest(BaseModel):
    order_id: str = Field(min_length=1, max_length=40)
    amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    reason: str = Field(min_length=3, max_length=255)
    actor_user_id: str = Field(min_length=1, max_length=128)
    idempotency_key: str = Field(min_length=8, max_length=128)


class SettlementRequest(BaseModel):
    recipient_type: Literal["restaurant", "delivery_partner"]
    recipient_id: str = Field(min_length=1, max_length=128)
    idempotency_key: str = Field(min_length=8, max_length=128)


class SettlementPaidRequest(BaseModel):
    transaction_reference: str = Field(min_length=4, max_length=128)


def _substitution_decision_replay(
    payload_json: str | None,
    actor_user_id: str,
    request_payload: dict[str, Any],
    *,
    expected_order_id: str | None = None,
    expected_item_id: int | None = None,
) -> dict[str, Any]:
    """Validate and return a versioned replay; legacy and malformed rows conflict safely."""
    try:
        saved = json.loads(payload_json or "")
    except (TypeError, ValueError):
        saved = None
    if not isinstance(saved, dict):
        raise HTTPException(status_code=409, detail="Stored substitution decision is not replayable.")
    if "request" not in saved and "result" not in saved:
        raise HTTPException(status_code=409, detail="Legacy substitution decision cannot verify this retry.")
    stored_request = saved.get("request")
    if (set(saved) != {"version", "request", "result"}
            or type(saved.get("version")) is not int
            or saved.get("version") != 1
            or not isinstance(stored_request, dict)
            or set(stored_request) != {"user_id", "approved", "note"}
            or not isinstance(stored_request.get("user_id"), str)
            or not stored_request["user_id"].strip()
            or type(stored_request.get("approved")) is not bool
            or (stored_request.get("note") is not None and not isinstance(stored_request.get("note"), str))
            or not isinstance(saved.get("result"), dict)
            or str(actor_user_id) != str(request_payload.get("user_id"))
            or stored_request != request_payload):
        raise HTTPException(status_code=409, detail="Idempotency-Key was already used with a different substitution decision.")
    result = saved["result"]
    common_valid = (
        isinstance(result.get("order_id"), str)
        and bool(result["order_id"])
        and type(result.get("item_id")) is int
        and result["item_id"] > 0
        and (expected_order_id is None or result["order_id"] == expected_order_id)
        and (expected_item_id is None or result["item_id"] == expected_item_id)
    )
    rejected_valid = (
        result.get("status") == "rejected"
        and set(result) == {"order_id", "item_id", "status"}
    )
    approved_fields = {
        "order_id", "item_id", "status", "price_delta", "subtotal", "final_total",
        "original_item_id", "original_title", "original_quantity", "substitute_item_id",
        "substitute_title", "substitute_quantity", "substitute_unit_price",
    }
    numeric_fields = ("price_delta", "subtotal", "final_total", "substitute_unit_price")
    approved_valid = (
        result.get("status") == "approved"
        and set(result) == approved_fields
        and all(type(result.get(name)) in {int, float} and math.isfinite(result[name]) for name in numeric_fields)
        and all(isinstance(result.get(name), str) and result[name] for name in ("original_item_id", "original_title", "substitute_item_id", "substitute_title"))
        and all(type(result.get(name)) is int and result[name] > 0 for name in ("original_quantity", "substitute_quantity"))
    )
    if not common_valid or not (rejected_valid or approved_valid):
        raise HTTPException(status_code=409, detail="Stored substitution decision result is malformed.")
    return result


def require_menu_service_key(
    x_menu_service_key: str | None = Header(default=None),
) -> None:
    """Protect order operations from direct unauthenticated callers."""
    if len(MENU_SERVICE_API_KEY) < 32:
        raise HTTPException(
            status_code=503,
            detail=(
                "Order service authentication is not configured. Set "
                "MENU_SERVICE_API_KEY to a value of at least 32 characters."
            ),
        )
    if not isinstance(x_menu_service_key, str) or not hmac.compare_digest(
        x_menu_service_key,
        MENU_SERVICE_API_KEY,
    ):
        raise HTTPException(
            status_code=401,
            detail="Order service authentication required.",
        )


def menu_service_key_is_valid(x_menu_service_key: str | None) -> bool:
    """Return True when the caller presented the configured menu service key."""
    if len(MENU_SERVICE_API_KEY) < 32:
        return False
    if not isinstance(x_menu_service_key, str):
        return False
    return hmac.compare_digest(x_menu_service_key, MENU_SERVICE_API_KEY)


def resolve_include_internal(
    *,
    include_demo: bool = False,
    include_internal: bool = False,
    x_menu_service_key: str | None,
) -> bool:
    """Allow internal demo/fixture catalog rows only for authenticated callers."""
    requested = bool(include_internal or include_demo)
    return requested and menu_service_key_is_valid(x_menu_service_key)


# Backwards-compatible name used by older call sites.
resolve_include_demo = resolve_include_internal


def assert_customer_catalog_access(
    menu: dict[str, Any] | None,
    *,
    subdomain: str,
    include_internal: bool,
) -> dict[str, Any]:
    """Deny customer access to non-marketplace listings unless internal access is authorized."""
    if menu is None or not menu.get("is_active", True):
        raise HTTPException(
            status_code=404,
            detail=f"Restaurant '{subdomain}' not found",
        )
    if not customer_discovery_allowed(menu, include_internal=include_internal):
        raise HTTPException(
            status_code=404,
            detail=demo_access_denied_detail(subdomain),
        )
    return menu


def _menu_item_is_available(item: dict[str, Any]) -> bool:
    """Fail closed on explicit or malformed availability metadata."""
    for field in ("available", "is_available", "is_active"):
        if field in item and (
            not isinstance(item[field], bool) or item[field] is False
        ):
            return False
    if "status" in item:
        if not isinstance(item["status"], str):
            return False
        if item["status"].strip().casefold() not in {
            "available",
            "active",
            "in stock",
            "in_stock",
        }:
            return False
    return True


# ------------------------------------------------------------------
# Menu
# ------------------------------------------------------------------

@app.get("/")
def get_menu(
    subdomain: str = Query(...),
    include_demo: bool = Query(default=False),
    include_internal: bool = Query(default=False),
    x_menu_service_key: str | None = Header(default=None),
    catalog_repository: PostgresCatalogRepository = Depends(get_catalog_repository),
):
    """
    Return the menu for a restaurant identified by its subdomain.
    """

    allow_internal = resolve_include_internal(
        include_demo=include_demo,
        include_internal=include_internal,
        x_menu_service_key=x_menu_service_key,
    )
    menu = catalog_repository.get_restaurant(subdomain)

    if menu is None:
        logger.warning(
            "Menu lookup failed: restaurant not found | subdomain=%s",
            subdomain,
        )

    menu = assert_customer_catalog_access(
        menu,
        subdomain=subdomain,
        include_internal=allow_internal,
    )

    items = menu["items"]
    logger.info(
        "Menu requested | subdomain=%s | item_count=%s",
        subdomain,
        len(items),
    )
    categories = list(
        dict.fromkeys(
            str(item.get("category")).strip()
            for item in items
            if str(item.get("category") or "").strip()
        )
    )

    return {
        "restaurant_name": menu["restaurant_name"],
        "name": menu["restaurant_name"],
        "subdomain": subdomain,
        "business_type": menu.get("business_type", "restaurant"),
        "listing_type": menu.get("listing_type"),
        "item_count": len(items),
        "available_item_count": sum(
            1 for item in items if _menu_item_is_available(item)
        ),
        "categories": categories,
        "description": menu.get("description"),
        "cuisine_types": menu.get("cuisine_types", []),
        "address": menu.get("address"),
        "locality": menu.get("locality"),
        "city": menu.get("city"),
        "delivery_available": menu.get("delivery_available"),
        "items": items,
    }


@app.get("/cities")
def get_cities(
    include_demo: bool = Query(default=False),
    include_internal: bool = Query(default=False),
    x_menu_service_key: str | None = Header(default=None),
    catalog_repository: PostgresCatalogRepository = Depends(get_catalog_repository),
):
    """List cities represented in the restaurant catalog."""
    allow_internal = resolve_include_internal(
        include_demo=include_demo,
        include_internal=include_internal,
        x_menu_service_key=x_menu_service_key,
    )
    cities = {}
    for restaurant in filter_customer_discovery_rows(
        catalog_repository.list_restaurants(),
        include_internal=allow_internal,
    ):
        if restaurant.get("city"):
            cities[restaurant["city"].casefold()] = {
                "name": restaurant["city"],
                "state": restaurant.get("state"),
                "country": restaurant.get("country"),
            }
    return {"cities": sorted(cities.values(), key=lambda city: city["name"])}


@app.get("/restaurants")
def get_restaurants(
    city: str | None = Query(default=None, max_length=160),
    cuisine: str | None = Query(default=None, max_length=80),
    locality: str | None = Query(default=None, max_length=180),
    q: str | None = Query(default=None, max_length=160),
    delivery: Literal["all", "available", "unavailable"] = Query(default="all"),
    diet: Literal["all", "vegetarian", "non-vegetarian"] = Query(default="all"),
    menu_price: Literal["all", "under-200", "200-400", "over-400"] = Query(default="all"),
    business_type: Literal["all", "restaurant", "grocery", "supermarket", "convenience"] = Query(default="all"),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    sort: Literal["name", "rating", "delivery-time", "minimum-order"] = Query(default="name"),
    offset: int = Query(default=0, ge=0, le=10000),
    limit: int = Query(default=50, ge=1, le=100),
    include_demo: bool = Query(default=False),
    include_internal: bool = Query(default=False),
    x_menu_service_key: str | None = Header(default=None),
    catalog_repository: PostgresCatalogRepository = Depends(get_catalog_repository),
):
    """List and filter restaurants without mixing tenant-specific menu rows."""
    allow_internal = resolve_include_internal(
        include_demo=include_demo,
        include_internal=include_internal,
        x_menu_service_key=x_menu_service_key,
    )
    all_rows = [
        row
        for row in filter_customer_discovery_rows(
            catalog_repository.list_restaurants(),
            include_internal=allow_internal,
        )
        if row.get("is_active", True)
    ]
    if business_type != "all":
        all_rows = [
            row for row in all_rows
            if str(row.get("business_type") or "restaurant").casefold() == business_type
        ]
    def build_facets(values: list[str]) -> list[dict[str, Any]]:
        counts: dict[str, int] = {}
        names: dict[str, str] = {}
        for value in values:
            normalized = value.strip().casefold()
            if normalized:
                names.setdefault(normalized, value.strip())
                counts[normalized] = counts.get(normalized, 0) + 1
        return [
            {"name": names[key], "count": counts[key]}
            for key in sorted(names, key=lambda value: names[value].casefold())
        ]

    def is_customer_cuisine(value: Any) -> bool:
        label = str(value or "").strip()
        return bool(label) and label.casefold() not in {
            "grocery",
            "restaurant",
            "synthetic",
            "supermarket",
            "convenience",
        }

    cities = build_facets([row["city"] for row in all_rows if row.get("city")])
    cuisines = build_facets([
        cuisine_name
        for row in all_rows
        for cuisine_name in row.get("cuisine_types", [])
        if is_customer_cuisine(cuisine_name)
    ])
    needle = (q or "").strip().casefold()
    city_filter = (city or "").strip().casefold()
    cuisine_filter = (cuisine or "").strip().casefold()
    locality_filter = (locality or "").strip().casefold()
    locality_source = [
        row for row in all_rows
        if not city_filter or (row.get("city") or "").casefold() == city_filter
    ]
    localities = build_facets([
        row["locality"] for row in locality_source if row.get("locality")
    ])
    rows = all_rows
    if city_filter:
        rows = [row for row in rows if (row.get("city") or "").casefold() == city_filter]
    if cuisine_filter:
        rows = [row for row in rows if any(cuisine_filter in value.casefold() for value in row.get("cuisine_types", []))]
    if locality_filter:
        rows = [row for row in rows if locality_filter in (row.get("locality") or "").casefold()]
    if delivery == "available":
        rows = [row for row in rows if row.get("delivery_available") is True]
    elif delivery == "unavailable":
        rows = [row for row in rows if row.get("delivery_available") is False]
    if diet != "all":
        wanted_vegetarian = diet == "vegetarian"
        rows = [row for row in rows if any(
            item.get("is_vegetarian") is wanted_vegetarian
            and _menu_item_is_available(item)
            for item in row.get("items", [])
        )]
    if menu_price != "all":
        def item_price(item: dict) -> float | None:
            try:
                value = float(item.get("base_price"))
            except (TypeError, ValueError):
                return None
            return value if math.isfinite(value) and value >= 0 else None

        def price_matches(item: dict) -> bool:
            value = item_price(item)
            if value is None or not _menu_item_is_available(item):
                return False
            if menu_price == "under-200":
                return value < 200
            if menu_price == "200-400":
                return 200 <= value <= 400
            return value > 400

        rows = [row for row in rows if any(
            price_matches(item) for item in row.get("items", [])
        )]
    if min_rating is not None:
        rows = [
            row for row in rows
            if row.get("average_rating") is not None
            and row["average_rating"] >= min_rating
        ]
    if needle:
        tokens = [part for part in needle.split() if part]
        def row_matches(row: dict) -> bool:
            haystack = " ".join(
                [
                    str(row.get("restaurant_name") or ""),
                    str(row.get("subdomain") or ""),
                    str(row.get("description") or ""),
                    str(row.get("locality") or ""),
                    str(row.get("city") or ""),
                    str(row.get("state") or ""),
                    str(row.get("country") or ""),
                    " ".join(str(value) for value in row.get("cuisine_types", [])),
                    " ".join(
                        str(item.get(field, ""))
                        for item in row.get("items", [])
                        for field in ("title", "category", "description", "ingredients")
                    ),
                ]
            ).casefold()
            # Prefer full-phrase match, then require every token (so "manual test" still hits).
            if needle in haystack:
                return True
            return bool(tokens) and all(token in haystack for token in tokens)

        rows = [row for row in rows if row_matches(row)]
    if sort == "rating":
        rows.sort(key=lambda row: (
            row.get("average_rating") is None,
            -(row.get("average_rating") or 0),
            row["restaurant_name"].casefold(),
        ))
    elif sort == "delivery-time":
        rows.sort(key=lambda row: (
            row.get("delivery_estimate_minutes") is None,
            row.get("delivery_estimate_minutes") or 0,
            row["restaurant_name"].casefold(),
        ))
    elif sort == "minimum-order":
        rows.sort(key=lambda row: (
            row.get("minimum_order_value") is None,
            row.get("minimum_order_value") or 0,
            row["restaurant_name"].casefold(),
        ))
    else:
        rows.sort(key=lambda row: row["restaurant_name"].casefold())
    total = len(rows)
    page = rows[offset:offset + limit]
    restaurants = []
    for menu in page:
        available_items = [
            item for item in menu["items"] if _menu_item_is_available(item)
        ]
        prices = []
        for item in available_items:
            try:
                price = float(item.get("base_price"))
            except (TypeError, ValueError):
                continue
            if math.isfinite(price) and price >= 0:
                prices.append(price)
        restaurants.append({
            "subdomain": menu["subdomain"],
            "name": menu["restaurant_name"],
            "business_type": menu.get("business_type") or "restaurant",
            "item_count": len(menu["items"]),
            "available_item_count": len(available_items),
            "description": menu.get("description"),
            "cuisine_types": [
                cuisine_name
                for cuisine_name in (menu.get("cuisine_types") or [])
                if str(cuisine_name).strip()
                and str(cuisine_name).casefold() not in {
                    "grocery",
                    "restaurant",
                    "synthetic",
                    "supermarket",
                    "convenience",
                }
            ],
            "address": menu.get("address"),
            "locality": menu.get("locality"),
            "city": menu.get("city"),
            "state": menu.get("state"),
            "country": menu.get("country"),
            "postal_code": menu.get("postal_code"),
            "latitude": menu.get("latitude"),
            "longitude": menu.get("longitude"),
            "source_url": menu.get("source_url"),
            "coordinate_source_url": menu.get("coordinate_source_url"),
            "listing_type": menu.get("listing_type"),
            "average_rating": menu.get("average_rating"),
            "delivery_estimate_minutes": menu.get("delivery_estimate_minutes"),
            "minimum_order_value": menu.get("minimum_order_value"),
            "delivery_available": menu.get("delivery_available"),
            "menu_price_min": min(prices) if prices else None,
            "menu_price_max": max(prices) if prices else None,
            "vegetarian_available": any(item.get("is_vegetarian") is True for item in available_items),
            "non_vegetarian_available": any(item.get("is_vegetarian") is False for item in available_items),
            "searchable_dishes": [item.get("title", "") for item in menu["items"]],
            "searchable_menu_terms": list(dict.fromkeys(
                str(item[field]).strip()
                for item in menu["items"]
                for field in ("category", "ingredients")
                if item.get(field)
            )),
        })
    return {
        "restaurants": restaurants,
        "total": total,
        "offset": offset,
        "limit": limit,
        "facets": {"cities": cities, "cuisines": cuisines, "localities": localities},
    }


@app.get("/restaurants/{subdomain}")
def get_restaurant(
    subdomain: str,
    category: str | None = Query(default=None, max_length=160),
    q: str | None = Query(default=None, max_length=160),
    include_demo: bool = Query(default=False),
    include_internal: bool = Query(default=False),
    x_menu_service_key: str | None = Header(default=None),
    catalog_repository: PostgresCatalogRepository = Depends(get_catalog_repository),
):
    """Return a PostgreSQL restaurant record and its real menu catalog."""
    allow_internal = resolve_include_internal(
        include_demo=include_demo,
        include_internal=include_internal,
        x_menu_service_key=x_menu_service_key,
    )
    menu = assert_customer_catalog_access(
        catalog_repository.get_restaurant(subdomain),
        subdomain=subdomain,
        include_internal=allow_internal,
    )

    items = menu["items"]
    if category:
        items = [item for item in items if (item.get("category") or "").casefold() == category.strip().casefold()]
    if q:
        needle = q.strip().casefold()
        items = [item for item in items if any(
            needle in str(item.get(field, "")).casefold()
            for field in ("title", "description", "category", "ingredients")
        )]
    categories = list(dict.fromkeys(
        item.get("category")
        for item in items
        if isinstance(item.get("category"), str) and item["category"].strip()
    ))
    return {
        "subdomain": subdomain,
        "name": menu["restaurant_name"],
        "business_type": menu.get("business_type", "restaurant"),
        "item_count": len(items),
        "total_item_count": len(menu["items"]),
        "available_item_count": sum(
            1 for item in items if _menu_item_is_available(item)
        ),
        "categories": categories,
        "items": items,
        "description": menu.get("description"),
        "cuisine_types": menu.get("cuisine_types", []),
        "address": menu.get("address"),
        "locality": menu.get("locality"),
        "city": menu.get("city"),
        "state": menu.get("state"),
        "country": menu.get("country"),
        "postal_code": menu.get("postal_code"),
        "latitude": menu.get("latitude"),
        "longitude": menu.get("longitude"),
        "source_url": menu.get("source_url"),
        "coordinate_source_url": menu.get("coordinate_source_url"),
        "listing_type": menu.get("listing_type"),
        "average_rating": menu.get("average_rating"),
        "delivery_estimate_minutes": menu.get("delivery_estimate_minutes"),
        "minimum_order_value": menu.get("minimum_order_value"),
        "delivery_available": menu.get("delivery_available"),
    }


@app.get("/products")
def search_products(
    q: str | None = Query(default=None, max_length=160),
    subdomain: str | None = Query(default=None, max_length=255),
    category: str | None = Query(default=None, max_length=160),
    brand: str | None = Query(default=None, max_length=160),
    available_only: bool = Query(default=True),
    include_demo: bool = Query(default=False),
    include_internal: bool = Query(default=False),
    x_menu_service_key: str | None = Header(default=None),
    catalog_repository: PostgresCatalogRepository = Depends(get_catalog_repository),
):
    """Search store-specific products without creating a second catalog."""
    allow_internal = resolve_include_internal(
        include_demo=include_demo,
        include_internal=include_internal,
        x_menu_service_key=x_menu_service_key,
    )
    rows = filter_customer_discovery_rows(
        catalog_repository.list_restaurants(),
        include_internal=allow_internal,
    )
    needle = (q or "").strip().casefold()
    category_filter = (category or "").strip().casefold()
    brand_filter = (brand or "").strip().casefold()
    results = []
    for store in rows:
        if subdomain and store["subdomain"] != subdomain:
            continue
        for item in store.get("items", []):
            if available_only and not _menu_item_is_available(item):
                continue
            if category_filter and category_filter not in str(item.get("category", "")).casefold():
                continue
            if brand_filter and brand_filter not in str(item.get("brand", "")).casefold():
                continue
            searchable = " ".join(str(item.get(key, "")) for key in ("title", "description", "brand", "category")).casefold()
            if needle and needle not in searchable:
                continue
            results.append({"subdomain": store["subdomain"], "store_name": store["restaurant_name"], "business_type": store.get("business_type", "restaurant"), **item})
    return {"products": results}


# ------------------------------------------------------------------
# Health
# ------------------------------------------------------------------

@app.get("/health")
def health_check():
    """Report that the process can answer HTTP requests."""
    return {
        "status": "ok",
        "service": "menu-backend",
    }


@app.get("/ready")
def readiness_check():
    """Report readiness only when order storage and the catalog are usable."""
    try:
        repository = get_order_repository()
        catalog_repository = get_catalog_repository()
        if not repository.health() or not catalog_repository.health():
            raise HTTPException(status_code=503, detail="Menu service dependencies are unavailable.")
    except (HTTPException, OrderStorageUnavailable, SQLAlchemyError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail="Menu service dependencies are unavailable.") from exc
    return {
        "status": "ready",
        "checks": {"orders": "ok", "catalog": "ok"},
    }


# ------------------------------------------------------------------
# Orders
# ------------------------------------------------------------------

@app.post(
    "/orders",
    status_code=201,
    dependencies=[Depends(require_menu_service_key)],
)
def create_order(
    order: OrderRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    repository: OrderRepository = Depends(get_order_repository),
    catalog_repository: PostgresCatalogRepository = Depends(get_catalog_repository),
):
    """
    Validate an order against the current menu and persist it
    for local development.

    Menu prices and variation prices are always authoritative.
    Client-submitted prices are never trusted.
    """

    if not isinstance(idempotency_key, str) or not 8 <= len(idempotency_key) <= 128:
        raise HTTPException(status_code=400, detail="A valid idempotency key is required.")

    fingerprint = request_fingerprint(order.model_dump(mode="json"))
    try:
        replay = repository.get_idempotent_order(
            user_id=order.user_id,
            subdomain=order.subdomain,
            idempotency_key=idempotency_key,
            fingerprint=fingerprint,
        )
    except IdempotencyConflict as exc:
        _log_order_event("order.idempotency_conflict", level=logging.WARNING)
        raise HTTPException(
            status_code=409,
            detail="The idempotency key was already used for a different order.",
        ) from exc
    except (OrderStorageUnavailable, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail="Order storage is temporarily unavailable.") from exc
    if replay is not None:
        _log_order_event("order.idempotent_replay", subdomain=order.subdomain)
        return replay

    logger.info(
        "Order creation requested | restaurant=%s | subdomain=%s | item_count=%s",
        order.restaurant_name,
        order.subdomain,
        len(order.items),
    )

    menu = catalog_repository.get_restaurant(order.subdomain)

    if menu is None or menu["restaurant_name"] != order.restaurant_name:
        logger.warning(
            "Order rejected: invalid restaurant or subdomain | restaurant=%s | subdomain=%s",
            order.restaurant_name,
            order.subdomain,
        )

        raise HTTPException(
            status_code=400,
            detail="Restaurant or subdomain is invalid",
        )

    if not menu.get("is_active", True) or menu.get("operational_status", "active") != "active" or not menu.get("accepting_orders", True):
        raise HTTPException(status_code=409, detail=menu.get("temporary_closure_reason") or "This restaurant is not currently accepting orders.")

    menu_items = {
        item["id"]: item
        for item in menu["items"]
    }

    confirmed_items = []
    subtotal = Decimal("0.00")

    for submitted_item in order.items:

        menu_item = menu_items.get(
            submitted_item.item_id
        )

        if menu_item is None:
            logger.warning(
                "Order rejected: unknown item | item_id=%s",
                submitted_item.item_id,
            )

            raise HTTPException(
                status_code=400,
                detail=(
                    f"Unknown item "
                    f"'{submitted_item.item_id}'"
                ),
            )

        if not _menu_item_is_available(menu_item):
            raise HTTPException(
                status_code=409,
                detail="Menu item is not currently available",
            )

        if submitted_item.title != menu_item["title"]:
            logger.warning(
                "Order rejected: item title mismatch | item_id=%s",
                submitted_item.item_id,
            )

            raise HTTPException(
                status_code=400,
                detail=(
                    "Submitted item title "
                    "does not match the menu"
                ),
            )

        menu_variations = menu_item.get(
            "variations",
            [],
        )

        if not isinstance(menu_variations, list):
            logger.error(
                "Invalid menu variation data | item_id=%s",
                submitted_item.item_id,
            )

            raise HTTPException(
                status_code=400,
                detail=(
                    "Menu variation data is invalid "
                    "for this item"
                ),
            )

        # ---------------------------------------------------------
        # Items WITH variations
        # ---------------------------------------------------------

        if menu_variations:

            if submitted_item.variation is None:
                logger.warning(
                    "Order rejected: missing variation | item_id=%s",
                    submitted_item.item_id,
                )

                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"A variation must be selected "
                        f"for '{menu_item['title']}'"
                    ),
                )

            if not isinstance(
                submitted_item.variation,
                dict,
            ):
                logger.warning(
                    "Order rejected: invalid variation payload | item_id=%s",
                    submitted_item.item_id,
                )

                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Submitted variation "
                        "is invalid"
                    ),
                )

            submitted_variation_id = (
                submitted_item.variation.get("id")
            )

            if not submitted_variation_id:
                logger.warning(
                    "Order rejected: missing variation ID | item_id=%s",
                    submitted_item.item_id,
                )

                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Submitted variation ID "
                        "is required"
                    ),
                )

            menu_variation = next(
                (
                    variation
                    for variation in menu_variations
                    if isinstance(variation, dict)
                    and variation.get("id")
                    == submitted_variation_id
                ),
                None,
            )

            if menu_variation is None:
                logger.warning(
                    "Order rejected: unavailable variation | item_id=%s | variation_id=%s",
                    submitted_item.item_id,
                    submitted_variation_id,
                )

                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Variation "
                        f"'{submitted_variation_id}' "
                        f"is not available for "
                        f"'{menu_item['title']}'"
                    ),
                )

            raw_variation_price = menu_variation.get(
                "price"
            )

            try:
                authoritative_price = float(
                    raw_variation_price
                )
            except (
                TypeError,
                ValueError,
            ):
                logger.error(
                    "Invalid variation pricing in menu | item_id=%s | variation_id=%s",
                    submitted_item.item_id,
                    submitted_variation_id,
                )

                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Selected menu variation "
                        "has invalid pricing"
                    ),
                )

            if not isfinite(authoritative_price) or authoritative_price < 0:
                logger.error(
                    "Negative variation pricing in menu | item_id=%s | variation_id=%s",
                    submitted_item.item_id,
                    submitted_variation_id,
                )

                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Selected menu variation "
                        "has invalid pricing"
                    ),
                )

            try:
                submitted_price = float(
                    submitted_item.base_price
                )
            except (
                TypeError,
                ValueError,
            ):
                logger.warning(
                    "Order rejected: invalid submitted price | item_id=%s",
                    submitted_item.item_id,
                )

                raise HTTPException(
                    status_code=400,
                    detail="Submitted item price is invalid",
                )

            if not isfinite(submitted_price):
                raise HTTPException(
                    status_code=400,
                    detail="Submitted item price is invalid",
                )

            if submitted_price != authoritative_price:
                logger.warning(
                    "Order rejected: price mismatch | item_id=%s | variation_id=%s | submitted=%s | authoritative=%s",
                    submitted_item.item_id,
                    submitted_variation_id,
                    submitted_price,
                    authoritative_price,
                )

                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Submitted item price does not "
                        "match the selected menu variation"
                    ),
                )

            authoritative_variation = {
                "id": menu_variation["id"],
                "name": str(
                    menu_variation.get(
                        "name",
                        "",
                    )
                ),
                "price": str(
                    menu_variation["price"]
                ),
            }

        # ---------------------------------------------------------
        # Items WITHOUT variations
        # ---------------------------------------------------------

        else:

            if submitted_item.variation is not None:
                logger.warning(
                    "Order rejected: variation supplied for non-variation item | item_id=%s",
                    submitted_item.item_id,
                )

                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"'{menu_item['title']}' "
                        "does not have variations"
                    ),
                )

            try:
                submitted_price = float(submitted_item.base_price)
                authoritative_price = float(menu_item["base_price"])
            except (
                TypeError,
                ValueError,
                KeyError,
            ):
                logger.warning(
                    "Order rejected: invalid submitted price | item_id=%s",
                    submitted_item.item_id,
                )

                raise HTTPException(
                    status_code=400,
                    detail="Submitted item price is invalid",
                )

            if (
                not isfinite(submitted_price)
                or not isfinite(authoritative_price)
                or authoritative_price < 0
            ):
                raise HTTPException(
                    status_code=409,
                    detail="Menu item has invalid pricing and cannot be ordered.",
                )

            if submitted_price != authoritative_price:
                logger.warning(
                    "Order rejected: price mismatch | item_id=%s | submitted=%s | authoritative=%s",
                    submitted_item.item_id,
                    submitted_price,
                    authoritative_price,
                )

                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Submitted item price "
                        "does not match the menu"
                    ),
                )

            authoritative_variation = None

        # ---------------------------------------------------------
        # Build authoritative order item
        # ---------------------------------------------------------

        subtotal += (
            Decimal(str(authoritative_price))
            * submitted_item.quantity
        )
        if not subtotal.is_finite() or subtotal > Decimal("9999999999.99"):
            raise HTTPException(
                status_code=422,
                detail="Order total exceeds the supported range.",
            )

        confirmed_items.append(
            {
                "item_id": menu_item["id"],
                "title": menu_item["title"],
                "quantity": submitted_item.quantity,
                "base_price": authoritative_price,
                "variation": authoritative_variation,
            }
        )

    subtotal = subtotal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    discount_amount = Decimal("0.00")
    loyalty_discount_amount = Decimal("0.00")
    loyalty_points_redeemed = 0
    coupon_code = None
    if order.pricing_adjustment is not None:
        adjustment = order.pricing_adjustment
        if adjustment.coupon_code is not None:
            coupon_code = adjustment.coupon_code.strip().upper()
            if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{2,63}", coupon_code):
                raise HTTPException(status_code=422, detail="Coupon code is invalid.")
        discount_amount = adjustment.discount_amount.quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        loyalty_discount_amount = adjustment.loyalty_discount_amount.quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        loyalty_points_redeemed = adjustment.loyalty_points_redeemed
        if discount_amount + loyalty_discount_amount > subtotal:
            raise HTTPException(
                status_code=422,
                detail="The combined discounts exceed the eligible order amount.",
            )
    final_total = (
        subtotal - discount_amount - loyalty_discount_amount
    ).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    try:
        created_order, replayed = repository.create_order({
            "restaurant_name": menu["restaurant_name"],
            "subdomain": order.subdomain,
            "user_id": order.user_id,
            "idempotency_key": idempotency_key,
            "request_fingerprint": fingerprint,
            "items": confirmed_items,
            "subtotal": float(subtotal),
            "discount_amount": float(discount_amount),
            "loyalty_discount_amount": float(loyalty_discount_amount),
            "loyalty_points_redeemed": loyalty_points_redeemed,
            "final_total": float(final_total),
            "coupon_code": coupon_code,
            "delivery_address": order.delivery_address.model_dump(mode="json"),
            "substitution_preference": order.substitution_preference,
            "substitution_notes": order.substitution_notes,
            "payment_method": order.payment_method,
            "commission_rate": Decimal(os.getenv("PLATFORM_COMMISSION_RATE", "0.10")),
        })
    except IdempotencyConflict as exc:
        _log_order_event("order.idempotency_conflict", level=logging.WARNING)
        raise HTTPException(
            status_code=409,
            detail="The idempotency key was already used for a different order.",
        ) from exc
    except InsufficientInventory as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (OrderStorageUnavailable, RuntimeError) as exc:
        _log_order_event("order.persistence_failure", level=logging.ERROR, subdomain=order.subdomain)
        raise HTTPException(
            status_code=503,
            detail="Order storage is temporarily unavailable.",
        ) from exc

    _log_order_event(
        "order.idempotent_replay" if replayed else "order.accepted",
        subdomain=order.subdomain,
        item_count=len(confirmed_items),
    )
    return created_order


# ------------------------------------------------------------------
# Order status
# ------------------------------------------------------------------

@app.get(
    "/orders/{order_id}",
    dependencies=[Depends(require_menu_service_key)],
)
def get_order(
    order_id: str,
    subdomain: str = Query(..., min_length=1),
    user_id: str = Query(..., min_length=1, max_length=128),
    repository: OrderRepository = Depends(get_order_repository),
):
    try:
        order = repository.get_order(order_id, user_id=user_id, subdomain=subdomain)
    except OrderStorageUnavailable as exc:
        raise HTTPException(status_code=503, detail="Order storage is temporarily unavailable.") from exc

    if order is None:
        _log_order_event("order.lookup_not_found", level=logging.WARNING)

        raise HTTPException(
            status_code=404,
            detail="Order not found",
        )

    _log_order_event("order.status_retrieved", status=order["status"])

    return order


# ------------------------------------------------------------------
# Order cancellation
# ------------------------------------------------------------------

@app.post(
    "/orders/{order_id}/lifecycle",
    dependencies=[Depends(require_menu_service_key)],
)
def transition_order(
    order_id: str,
    request: OrderLifecycleRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    repository: OrderRepository = Depends(get_order_repository),
):
    if not isinstance(idempotency_key, str) or not 8 <= len(idempotency_key) <= 128:
        raise HTTPException(status_code=400, detail="A valid idempotency key is required.")
    if request.subdomain.strip() != request.subdomain:
        raise HTTPException(status_code=400, detail="Restaurant scope is invalid.")
    try:
        order = repository.transition_order(
            order_id,
            user_id=request.user_id,
            subdomain=request.subdomain,
            expected_status=request.expected_status,
            target_status=request.target_status,
            actor_user_id=request.actor_user_id,
            actor_role=request.actor_role,
            idempotency_key=idempotency_key,
        )
    except IdempotencyConflict as exc:
        raise HTTPException(
            status_code=409,
            detail="Order lifecycle transition conflicts with its current state.",
        ) from exc
    except OrderStorageUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="Order storage is temporarily unavailable.",
        ) from exc
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    if request.target_status == "delivered" and request.actor_role == "delivery_partner":
        partner_id = order.get("delivery_partner_user_id")
        try:
            earning = Decimal(os.getenv("DELIVERY_PARTNER_EARNING_INR", "35.00"))
        except Exception:
            raise HTTPException(status_code=503, detail="Delivery earning configuration is invalid.") from None
        if not partner_id or earning <= 0:
            raise HTTPException(status_code=503, detail="Delivery earning configuration is invalid.")
        with repository.sessions() as session, session.begin():
            add_delivery_earning(session, order_id=order_id, partner_user_id=partner_id, amount=earning)
    return order


def _substitution_item(session, *, order_id: str, item_id: int, user_id: str, subdomain: str):
    return session.execute(text("""
        SELECT oi.*, o.status AS order_status, o.substitution_preference, o.subtotal AS order_subtotal,
               o.final_total AS order_final_total, o.user_id AS order_user_id, o.subdomain AS order_subdomain
        FROM menu_backend.order_items oi
        JOIN menu_backend.orders o ON o.id=oi.order_id
        WHERE oi.id=:item_id AND oi.order_id=:order_id AND o.user_id=:user_id AND o.subdomain=:subdomain
        FOR UPDATE
    """), {"item_id": item_id, "order_id": order_id, "user_id": user_id, "subdomain": subdomain}).mappings().first()


def _adjust_tracked_stock(session, *, subdomain: str, item_id: str, delta: int, actor_user_id: str, reason: str) -> None:
    inventory = session.execute(text("""
        SELECT id, stock_quantity FROM menu_backend.inventory_items
        WHERE restaurant_subdomain=:s AND item_id=:i AND track_inventory=true FOR UPDATE
    """), {"s": subdomain, "i": item_id}).mappings().first()
    if inventory is None:
        return
    quantity = int(inventory["stock_quantity"]) + delta
    if quantity < 0:
        raise InsufficientInventory("The proposed substitute does not have enough stock.")
    session.execute(text("UPDATE menu_backend.inventory_items SET stock_quantity=:q, updated_at=now() WHERE id=:id"), {"q": quantity, "id": inventory["id"]})
    session.execute(text("INSERT INTO menu_backend.inventory_adjustments (inventory_item_id,delta,resulting_quantity,reason,actor_user_id) VALUES (:id,:d,:q,:r,NULL)"), {"id": inventory["id"], "d": delta, "q": quantity, "r": reason})
    if quantity == 0:
        session.execute(text("UPDATE menu_backend.menu_items SET is_available=false WHERE id=:i AND restaurant_subdomain=:s"), {"i": item_id, "s": subdomain})
    elif delta > 0:
        session.execute(text("UPDATE menu_backend.menu_items SET is_available=true WHERE id=:i AND restaurant_subdomain=:s"), {"i": item_id, "s": subdomain})


@app.get("/orders/{order_id}/substitutions", dependencies=[Depends(require_menu_service_key)])
def list_substitutions(
    order_id: str,
    subdomain: str = Query(..., min_length=1),
    user_id: str = Query(..., min_length=1, max_length=128),
    repository: OrderRepository = Depends(get_order_repository),
):
    try:
        order = repository.get_order(order_id, user_id=user_id, subdomain=subdomain)
    except OrderStorageUnavailable as exc:
        raise HTTPException(status_code=503, detail="Order storage is temporarily unavailable.") from exc
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    with repository.sessions() as session:
        rows = session.execute(text("""
            SELECT oi.id AS order_item_id,
                   oi.item_id AS original_item_id,
                   oi.title,
                   oi.title AS original_title,
                   oi.quantity,
                   oi.unit_price AS base_price,
                   oi.unit_price AS original_unit_price,
                   oi.substitution_status,
                   oi.substitute_item_id,
                   oi.substitute_title,
                   oi.substitute_quantity,
                   oi.substitute_unit_price,
                   oi.substitution_note,
                   oi.substitution_expires_at
            FROM menu_backend.order_items oi
            WHERE oi.order_id=:o
            ORDER BY oi.position, oi.id
        """), {"o": order_id}).mappings().all()
    items = [dict(row) for row in rows]
    return {"order_id": order_id, "substitution_preference": order["substitution_preference"], "items": items}


@app.post("/orders/{order_id}/substitutions/{item_id}/propose", dependencies=[Depends(require_menu_service_key)])
def propose_substitution(
    order_id: str,
    item_id: int,
    request: SubstitutionProposalRequest,
    subdomain: str = Query(..., min_length=1),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    repository: OrderRepository = Depends(get_order_repository),
):
    if request.actor_role != "restaurant_partner":
        raise HTTPException(status_code=403, detail="Only the store can propose a substitute.")
    try:
        with repository.sessions() as session, session.begin():
            if idempotency_key:
                replay = session.execute(text("SELECT payload_json FROM menu_backend.substitution_events WHERE order_id=:o AND order_item_id=:i AND action='proposal' AND idempotency_key=:k"), {"o": order_id, "i": item_id, "k": idempotency_key}).scalar_one_or_none()
                if replay:
                    return json.loads(replay)
            item = _substitution_item(session, order_id=order_id, item_id=item_id, user_id=request.user_id, subdomain=subdomain)
            if item is None:
                raise HTTPException(status_code=404, detail="Order item not found.")
            if item["order_status"] not in {"confirmed", "preparing"}:
                raise HTTPException(status_code=409, detail="Substitutions are no longer allowed for this order.")
            if item["substitution_preference"] == "reject":
                raise HTTPException(status_code=409, detail="The customer does not allow substitutions.")
            if item["substitution_status"] == "proposed":
                if str(item["substitute_item_id"]) == request.substitute_item_id and int(item["substitute_quantity"]) == request.quantity:
                    return {"order_id": order_id, "item_id": item_id, "status": "proposed", "substitute_item_id": item["substitute_item_id"], "substitute_title": item["substitute_title"], "substitute_quantity": item["substitute_quantity"], "substitute_unit_price": float(item["substitute_unit_price"]), "note": item["substitution_note"]}
                raise HTTPException(status_code=409, detail="This item already has a pending substitution proposal.")
            candidate = session.execute(text("SELECT id,title,price,is_available FROM menu_backend.menu_items WHERE id=:i AND restaurant_subdomain=:s"), {"i": request.substitute_item_id, "s": subdomain}).mappings().first()
            if candidate is None or not candidate["is_available"]:
                raise HTTPException(status_code=409, detail="The proposed substitute is unavailable.")
            response_body = {"order_id": order_id, "item_id": item_id, "status": "proposed", "substitute_item_id": candidate["id"], "substitute_title": candidate["title"], "substitute_quantity": request.quantity, "substitute_unit_price": float(candidate["price"]), "note": request.note}
            session.execute(text("""UPDATE menu_backend.order_items SET substitution_status='proposed', substitute_item_id=:si,
                substitute_title=:st, substitute_quantity=:sq, substitute_unit_price=:sp, substitution_note=:n,
                substitution_resolved_at=NULL, substitution_expires_at=now() + interval '30 minutes' WHERE id=:id"""), {"si": candidate["id"], "st": candidate["title"], "sq": request.quantity, "sp": candidate["price"], "n": request.note, "id": item_id})
            session.execute(text("INSERT INTO menu_backend.substitution_events (order_id,order_item_id,action,actor_user_id,idempotency_key,payload_json) VALUES (:o,:i,'proposal',:a,:k,:p)"), {"o": order_id, "i": item_id, "a": request.actor_user_id, "k": idempotency_key, "p": json.dumps(response_body, separators=(",", ":"))})
            session.flush()
        return response_body
    except InsufficientInventory as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Substitution storage is temporarily unavailable.") from exc


@app.post("/orders/{order_id}/substitutions/{item_id}/decision", dependencies=[Depends(require_menu_service_key)])
def decide_substitution(
    order_id: str,
    item_id: int,
    request: SubstitutionDecisionRequest,
    subdomain: str = Query(..., min_length=1),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    repository: OrderRepository = Depends(get_order_repository),
):
    if idempotency_key is None or not idempotency_key.strip() or len(idempotency_key.strip()) > 128:
        raise HTTPException(status_code=422, detail="A valid Idempotency-Key between 1 and 128 characters is required.")
    idempotency_key = idempotency_key.strip()
    normalized_user_id = request.user_id.strip()
    normalized_note = request.note.strip() if request.note and request.note.strip() else None
    request_payload = {
        "user_id": normalized_user_id,
        "approved": request.approved,
        "note": normalized_note,
    }
    expired = False
    try:
        with repository.sessions() as session, session.begin():
            # Lock the proposal row before looking up an idempotency record.
            # Concurrent retries can otherwise both miss the event row, after
            # which the loser observes a completed proposal and returns 409
            # instead of replaying the winner's result.
            item = _substitution_item(
                session,
                order_id=order_id,
                item_id=item_id,
                user_id=normalized_user_id,
                subdomain=subdomain,
            )
            if item is None:
                raise HTTPException(status_code=404, detail="Order item not found.")
            replay_row = session.execute(text("SELECT actor_user_id,payload_json FROM menu_backend.substitution_events WHERE order_id=:o AND order_item_id=:i AND action='decision' AND idempotency_key=:k FOR UPDATE"), {"o": order_id, "i": item_id, "k": idempotency_key}).mappings().first()
            if replay_row:
                return _substitution_decision_replay(
                    replay_row["payload_json"], replay_row["actor_user_id"], request_payload,
                    expected_order_id=order_id, expected_item_id=item_id,
                )
            if item["substitution_status"] == "unavailable":
                expiry_event = session.execute(text("SELECT 1 FROM menu_backend.substitution_events WHERE order_id=:o AND order_item_id=:i AND action='expiry'"), {"o": order_id, "i": item_id}).first()
                if expiry_event:
                    raise HTTPException(status_code=409, detail="This substitution proposal has expired.")
            if item["substitution_status"] != "proposed":
                raise HTTPException(status_code=409, detail="This item has no pending substitution proposal.")
            if item["substitution_expires_at"] is not None and item["substitution_expires_at"] <= datetime.now(timezone.utc):
                session.execute(text("UPDATE menu_backend.order_items SET substitution_status='unavailable', substitution_resolved_at=now(), substitution_note='Substitution proposal expired' WHERE id=:id"), {"id": item_id})
                expiry_payload = {"order_id": order_id, "item_id": item_id, "status": "expired"}
                session.execute(text("INSERT INTO menu_backend.substitution_events (order_id,order_item_id,action,actor_user_id,idempotency_key,payload_json) VALUES (:o,:i,'expiry',:a,:k,:p) ON CONFLICT (order_id,order_item_id,action,idempotency_key) DO NOTHING"), {
                    "o": order_id, "i": item_id, "a": normalized_user_id,
                    "k": f"expiry:{item_id}",
                    "p": json.dumps(expiry_payload, separators=(",", ":")),
                })
                expired = True
            if expired:
                response_body = {"order_id": order_id, "item_id": item_id, "status": "expired"}
            elif not request.approved:
                response_body = {"order_id": order_id, "item_id": item_id, "status": "rejected"}
                session.execute(text("UPDATE menu_backend.order_items SET substitution_status='rejected', substitution_note=:n, substitution_resolved_at=now(), substitution_expires_at=NULL WHERE id=:id"), {"n": normalized_note or "Customer rejected substitute", "id": item_id})
            elif not expired and item["substitution_preference"] == "reject":
                raise HTTPException(status_code=409, detail="The customer does not allow substitutions.")
            elif not expired:
                _adjust_tracked_stock(session, subdomain=subdomain, item_id=item["substitute_item_id"], delta=-int(item["substitute_quantity"]), actor_user_id=normalized_user_id, reason=f"Approved substitution for {order_id}")
                _adjust_tracked_stock(session, subdomain=subdomain, item_id=item["item_id"], delta=int(item["quantity"]), actor_user_id=normalized_user_id, reason=f"Original item release for {order_id}")
                delta = (float(item["substitute_unit_price"]) * int(item["substitute_quantity"])) - (float(item["unit_price"]) * int(item["quantity"]))
                session.execute(text("UPDATE menu_backend.orders SET subtotal=subtotal+:d, final_total=final_total+:d, updated_at=now() WHERE id=:id"), {"d": delta, "id": order_id})
                response_body = {"order_id": order_id, "item_id": item_id, "status": "approved", "price_delta": round(delta, 2), "subtotal": round(float(item["order_subtotal"]) + delta, 2), "final_total": round(float(item["order_final_total"]) + delta, 2), "original_item_id": item["item_id"], "original_title": item["title"], "original_quantity": item["quantity"], "substitute_item_id": item["substitute_item_id"], "substitute_title": item["substitute_title"], "substitute_quantity": item["substitute_quantity"], "substitute_unit_price": float(item["substitute_unit_price"])}
                session.execute(text("UPDATE menu_backend.order_items SET substitution_status='approved', substitution_note=:n, substitution_resolved_at=now(), substitution_expires_at=NULL WHERE id=:id"), {"n": normalized_note or "Customer approved substitute", "id": item_id})
            if not expired:
                stored = {"version": 1, "request": request_payload, "result": response_body}
                session.execute(text("INSERT INTO menu_backend.substitution_events (order_id,order_item_id,action,actor_user_id,idempotency_key,payload_json) VALUES (:o,:i,'decision',:a,:k,:p)"), {"o": order_id, "i": item_id, "a": normalized_user_id, "k": idempotency_key, "p": json.dumps(stored, separators=(",", ":"))})
        if expired:
            raise HTTPException(status_code=409, detail="This substitution proposal has expired.")
        return response_body
    except InsufficientInventory as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Substitution storage is temporarily unavailable.") from exc

@app.delete(
    "/orders/{order_id}",
    dependencies=[Depends(require_menu_service_key)],
)
def cancel_order(
    order_id: str,
    subdomain: str = Query(..., min_length=1),
    user_id: str = Query(..., min_length=1, max_length=128),
    repository: OrderRepository = Depends(get_order_repository),
):
    """
    Cancel an existing order while retaining it
    for later status lookup.
    """

    try:
        order = repository.get_order(order_id, user_id=user_id, subdomain=subdomain)
    except OrderStorageUnavailable as exc:
        raise HTTPException(status_code=503, detail="Order storage is temporarily unavailable.") from exc

    if order is None:
        _log_order_event("order.cancellation_not_found", level=logging.WARNING)

        raise HTTPException(
            status_code=404,
            detail="Order not found",
        )

    try:
        order = repository.cancel_order(order_id, user_id=user_id, subdomain=subdomain)
    except OrderStorageUnavailable as exc:
        raise HTTPException(status_code=503, detail="Order storage is temporarily unavailable.") from exc
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")

    _log_order_event("order.cancellation_confirmed", subdomain=subdomain)

    return order


@app.post("/payments/orders/{order_id}/attempts", dependencies=[Depends(require_menu_service_key)])
def start_payment(order_id: str, request: PaymentStartRequest, repository: OrderRepository = Depends(get_order_repository)):
    try:
        with repository.sessions() as session:
            return create_payment_attempt(session, order_id=order_id, customer_user_id=request.user_id, idempotency_key=request.idempotency_key)
    except LookupError:
        raise HTTPException(status_code=404, detail="Order was not found.") from None
    except TimeoutError:
        raise HTTPException(status_code=410, detail="Payment session expired. Place a new order.") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="Payment cannot be started for this order.") from exc
    except PaymentProviderError:
        raise HTTPException(status_code=503, detail="Payment provider is temporarily unavailable.") from None
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Payment storage is temporarily unavailable.") from None


@app.get("/payments/orders/{order_id}", dependencies=[Depends(require_menu_service_key)])
def payment_summary(order_id: str, user_id: str = Query(..., min_length=1, max_length=128), repository: OrderRepository = Depends(get_order_repository)):
    try:
        with repository.sessions() as session:
            return get_payment_summary(session, order_id=order_id, user_id=user_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="Order was not found.") from None


@app.post("/payments/orders/{order_id}/verify", dependencies=[Depends(require_menu_service_key)])
def verify_payment(order_id: str, request: PaymentVerifyRequest, repository: OrderRepository = Depends(get_order_repository)):
    try:
        with repository.sessions() as session:
            return verify_customer_payment(session, order_id=order_id, user_id=request.user_id, provider_order_id=request.provider_order_id, payment_id=request.payment_id, signature=request.signature)
    except LookupError:
        raise HTTPException(status_code=404, detail="Payment attempt was not found.") from None
    except TimeoutError:
        raise HTTPException(status_code=410, detail="Payment session expired.") from None
    except PermissionError:
        raise HTTPException(status_code=400, detail="Payment verification failed.") from None
    except ConnectionError:
        raise HTTPException(status_code=503, detail="Payment verification is temporarily unavailable.") from None
    except PaymentProviderError:
        raise HTTPException(status_code=503, detail="Payment provider is temporarily unavailable.") from None


@app.post("/payments/orders/{order_id}/test-result", dependencies=[Depends(require_menu_service_key)])
def test_payment_result(order_id: str, request: PaymentTestResultRequest, repository: OrderRepository = Depends(get_order_repository)):
    try:
        with repository.sessions() as session:
            return simulate_test_payment(session, order_id=order_id, user_id=request.user_id, success=request.success)
    except LookupError:
        raise HTTPException(status_code=404, detail="Payment attempt was not found.") from None
    except PermissionError:
        raise HTTPException(status_code=404, detail="Payment test mode is unavailable.") from None


@app.post("/payments/webhooks/{provider_name}")
async def payment_webhook(provider_name: str, request: Request, x_razorpay_signature: str | None = Header(default=None), x_razorpay_event_id: str | None = Header(default=None), repository: OrderRepository = Depends(get_order_repository)):
    raw_body = await request.body()
    signature = x_razorpay_signature or request.headers.get("x-test-signature", "")
    event_id = x_razorpay_event_id or request.headers.get("x-test-event-id", "")
    try:
        with repository.sessions() as session:
            result = process_webhook(session, provider_name=provider_name, event_id=event_id, raw_body=raw_body, signature=signature)
            return {"accepted": True, **result}
    except PermissionError:
        raise HTTPException(status_code=401, detail="Webhook signature is invalid.") from None
    except ValueError:
        raise HTTPException(status_code=400, detail="Webhook event is invalid.") from None
    except PaymentProviderError:
        raise HTTPException(status_code=503, detail="Payment provider verification is unavailable.") from None


@app.post("/payments/refunds", dependencies=[Depends(require_menu_service_key)])
def initiate_refund(request: RefundRequest, repository: OrderRepository = Depends(get_order_repository)):
    try:
        with repository.sessions() as session:
            return create_refund(session, order_id=request.order_id, actor_user_id=request.actor_user_id, amount=request.amount, reason=request.reason, idempotency_key=request.idempotency_key)
    except LookupError:
        raise HTTPException(status_code=404, detail="Order was not found.") from None
    except ValueError:
        raise HTTPException(status_code=409, detail="Refund amount or payment state is not eligible.") from None
    except PaymentProviderError:
        raise HTTPException(status_code=503, detail="Refund provider is temporarily unavailable.") from None


@app.get("/financials", dependencies=[Depends(require_menu_service_key)])
def financials(recipient_type: str | None = None, recipient_id: str | None = None, from_date: datetime | None = None, to_date: datetime | None = None, status: str | None = None, repository: OrderRepository = Depends(get_order_repository)):
    with repository.sessions() as session:
        return financial_report(session, recipient_type=recipient_type, recipient_id=recipient_id, from_date=from_date, to_date=to_date, status=status)


@app.post("/financials/settlements", dependencies=[Depends(require_menu_service_key)])
def new_settlement(request: SettlementRequest, repository: OrderRepository = Depends(get_order_repository)):
    try:
        with repository.sessions() as session:
            return create_settlement(session, recipient_type=request.recipient_type, recipient_id=request.recipient_id, idempotency_key=request.idempotency_key)
    except ValueError:
        raise HTTPException(status_code=409, detail="No settleable earnings are available.") from None


@app.post("/financials/settlements/{settlement_id}/paid", dependencies=[Depends(require_menu_service_key)])
def settle_paid(settlement_id: int, request: SettlementPaidRequest, repository: OrderRepository = Depends(get_order_repository)):
    try:
        with repository.sessions() as session:
            return mark_settlement_paid(session, settlement_id=settlement_id, transaction_reference=request.transaction_reference)
    except LookupError:
        raise HTTPException(status_code=404, detail="Settlement was not found.") from None
    except ValueError:
        raise HTTPException(status_code=409, detail="Settlement conflicts with its recorded status.") from None


# ------------------------------------------------------------------
# Local development entry point
# ------------------------------------------------------------------

def main():
    import uvicorn

    logger.info("Starting menu backend on port %s", PORT)

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=PORT,
    )


if __name__ == "__main__":
    main()
