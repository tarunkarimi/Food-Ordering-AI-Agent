"""Application router registration."""

from fastapi import APIRouter

from src.api.routes.ai_memory import router as ai_memory_router
from src.api.routes.auth import router as auth_router
from src.api.routes.cart import router as cart_router
from src.api.routes.chats import router as chat_router
from src.api.routes.customer_engagement import router as customer_engagement_router
from src.api.routes.orders import router as orders_router
from src.api.routes.payments import router as payments_router
from src.api.routes.notifications import router as notifications_router
from src.api.routes.support import router as support_router
from src.api.routes.operations import router as operations_router
from src.api.routes.promotions import router as promotions_router
from src.api.routes.ordering_intelligence import (
    router as ordering_intelligence_router,
)
from src.api.routes.preferences import router as preferences_router
from src.api.routes.delivery_addresses import router as delivery_addresses_router
from src.api.routes.reorder import router as reorder_router
from src.api.routes.persistent_ordering_intelligence import (
    router as persistent_ordering_intelligence_router,
)
from src.api.routes.restaurant_partner import router as restaurant_partner_router

api_router = APIRouter()

api_router.include_router(
    auth_router,
    prefix="/api/auth",
    tags=["authentication"],
)

api_router.include_router(
    cart_router,
    prefix="/api/cart",
    tags=["cart"],
)

api_router.include_router(
    orders_router,
    prefix="/api/orders",
    tags=["orders"],
)

api_router.include_router(
    payments_router,
    prefix="/api/payments",
    tags=["payments-and-financials"],
)

api_router.include_router(
    notifications_router,
    prefix="/api/notifications",
    tags=["customer-notifications"],
)

api_router.include_router(
    support_router,
    prefix="/api/support",
    tags=["customer-support"],
)

api_router.include_router(
    reorder_router,
    prefix="/api/orders",
    tags=["orders"],
)

api_router.include_router(
    ordering_intelligence_router,
    prefix="/api/ordering-intelligence",
    tags=["ordering-intelligence"],
)

api_router.include_router(
    persistent_ordering_intelligence_router,
    prefix="/api/persistent-ordering-intelligence",
    tags=["persistent-ordering-intelligence"],
)

api_router.include_router(
    ai_memory_router,
    prefix="/api/ai-memory",
    tags=["ai-memory"],
)

api_router.include_router(
    preferences_router,
    prefix="/api/preferences",
    tags=["preferences"],
)

api_router.include_router(
    delivery_addresses_router,
    prefix="/api/addresses",
    tags=["delivery-addresses"],
)

api_router.include_router(
    customer_engagement_router,
    prefix="/api/restaurants",
    tags=["customer-engagement"],
)

api_router.include_router(
    promotions_router,
    prefix="/api/offers",
    tags=["offers-and-loyalty"],
)

api_router.include_router(
    operations_router,
    prefix="/api/operations",
    tags=["operations"],
)

api_router.include_router(
    restaurant_partner_router,
    prefix="/api/partner",
    tags=["restaurant-partner"],
)

api_router.include_router(
    chat_router,
    prefix="/api/chats",
    tags=["workflows"],
)
