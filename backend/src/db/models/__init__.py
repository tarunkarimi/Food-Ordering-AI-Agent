"""Database model exports."""

from src.db.models.ai_memory import UserAIMemory
from src.db.models.cart import Cart, CartItem
from src.db.models.customer_engagement import RestaurantFavorite, RestaurantReview
from src.db.models.customer_operations import (
    CustomerNotification,
    CustomerSupportAudit,
    CustomerSupportRequest,
    NotificationDelivery,
    NotificationPreference,
)
from src.db.models.delivery import (
    DeliveryLocation,
    DeliveryPartnerProfile,
    DeliveryPartnerZone,
    DeliveryProof,
    DeliveryZone,
)
from src.db.models.login_attempt import LoginAttempt
from src.db.models.order_history import OrderHistory
from src.db.models.operations import (
    DeliveryAssignment,
    DeliveryAssignmentEvent,
    OrderLifecycleEvent,
    OrderLifecycleOutbox,
    PromotionAdminAuditEvent,
    UserRoleAssignment,
)
from src.db.models.order_operation import OrderOperation
from src.db.models.ordering_intelligence import (
    UserOrderingItemStat,
    UserOrderingProfile,
    UserOrderingRestaurantStat,
)
from src.db.models.ordering_processed_order import (
    UserOrderingProcessedOrder,
)
from src.db.models.promotions import (
    LoyaltyConfiguration,
    LoyaltyRedemptionReservation,
    LoyaltyTransaction,
    Promotion,
    PromotionRedemption,
)
from src.db.models.session import UserSession
from src.db.models.user import User, UserVerificationCode
from src.db.models.user_preferences import UserPreferences
from src.db.models.user_delivery_address import UserDeliveryAddress

__all__ = [
    "Cart",
    "CartItem",
    "CustomerNotification",
    "CustomerSupportAudit",
    "CustomerSupportRequest",
    "DeliveryAssignment",
    "DeliveryAssignmentEvent",
    "DeliveryLocation",
    "DeliveryPartnerProfile",
    "DeliveryPartnerZone",
    "DeliveryProof",
    "DeliveryZone",
    "LoginAttempt",
    "LoyaltyConfiguration",
    "LoyaltyRedemptionReservation",
    "LoyaltyTransaction",
    "OrderHistory",
    "NotificationDelivery",
    "NotificationPreference",
    "OrderLifecycleEvent",
    "OrderLifecycleOutbox",
    "OrderOperation",
    "Promotion",
    "PromotionAdminAuditEvent",
    "PromotionRedemption",
    "RestaurantFavorite",
    "RestaurantReview",
    "User",
    "UserAIMemory",
    "UserOrderingItemStat",
    "UserOrderingProfile",
    "UserOrderingRestaurantStat",
    "UserOrderingProcessedOrder",
    "UserPreferences",
    "UserDeliveryAddress",
    "UserRoleAssignment",
    "UserSession",
    "UserVerificationCode",
]
