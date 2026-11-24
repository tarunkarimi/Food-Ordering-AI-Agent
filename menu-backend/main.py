import logging
import hmac
import json
from math import isfinite
import os
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from order_storage import (
    IdempotencyConflict,
    OrderRepository,
    OrderStorageUnavailable,
    get_order_repository,
    request_fingerprint,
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


# ------------------------------------------------------------------
# Application
# ------------------------------------------------------------------

app = FastAPI(
    title="Food Ordering Menu Backend",
    description="Menu and order service for the Food Ordering AI Agent",
    version="1.0.0",
)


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


class OrderRequest(BaseModel):
    restaurant_name: str
    subdomain: str
    user_id: str = Field(min_length=1, max_length=128)
    items: list[OrderItemRequest] = Field(min_length=1)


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
def get_menu(subdomain: str = Query(...)):
    """
    Return the menu for a restaurant identified by its subdomain.
    """

    menu = MENUS.get(subdomain)

    if menu is None:
        logger.warning(
            "Menu lookup failed: restaurant not found | subdomain=%s",
            subdomain,
        )

        raise HTTPException(
            status_code=404,
            detail=f"Restaurant '{subdomain}' not found",
        )

    logger.info(
        "Menu requested | subdomain=%s | item_count=%s",
        subdomain,
        len(menu["items"]),
    )

    return {
        "restaurant_name": menu["restaurant_name"],
        "subdomain": subdomain,
        "items": menu["items"],
    }


# ------------------------------------------------------------------
# Health
# ------------------------------------------------------------------

@app.get("/health")
def health_check(repository: OrderRepository = Depends(get_order_repository)):
    try:
        repository.health()
    except OrderStorageUnavailable as exc:
        raise HTTPException(status_code=503, detail="Order storage is unavailable.") from exc
    return {
        "status": "ok",
        "service": "menu-backend",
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

    menu = MENUS.get(order.subdomain)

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

    menu_items = {
        item["id"]: item
        for item in menu["items"]
    }

    confirmed_items = []
    subtotal = 0.0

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
            authoritative_price
            * submitted_item.quantity
        )
        if not isfinite(subtotal) or subtotal > 9_999_999_999.99:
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

    try:
        created_order, replayed = repository.create_order({
            "restaurant_name": menu["restaurant_name"],
            "subdomain": order.subdomain,
            "user_id": order.user_id,
            "idempotency_key": idempotency_key,
            "request_fingerprint": fingerprint,
            "items": confirmed_items,
            "subtotal": round(subtotal, 2),
        })
    except IdempotencyConflict as exc:
        _log_order_event("order.idempotency_conflict", level=logging.WARNING)
        raise HTTPException(
            status_code=409,
            detail="The idempotency key was already used for a different order.",
        ) from exc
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
