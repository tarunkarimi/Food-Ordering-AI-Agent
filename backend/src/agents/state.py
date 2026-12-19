from typing import Annotated, List, Optional

from pydantic import BaseModel, Field
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict


class ItemVariation(BaseModel):
    id: str
    name: str
    price: str


class CartItemUnit(BaseModel):
    key: str
    quantity: int
    base_price: float
    variation: Optional[ItemVariation] = None


class CartItem(BaseModel):
    item_id: str
    title: str
    units: List[CartItemUnit]


class Cart(BaseModel):
    items: List[CartItem] = Field(default_factory=list)


class OrderState(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    cart: Optional[Cart]
    orderId: Optional[str]
    order_status: Optional[str]
    order_history_persisted: bool
    order_confirmation_pending: bool
    delivery_address: Optional[dict]
    delivery_address_draft: Optional[dict]
    delivery_address_updated_at: Optional[str]
    delivery_address_collection_pending: bool
    delivery_address_missing_fields: Optional[List[str]]
    delivery_address_review: Optional[dict]
    delivery_address_review_fingerprint: Optional[str]
    delivery_address_checkout_key: Optional[str]
    delivery_address_checkout_fingerprint: Optional[str]
    restaurant_name: str
    subdomain: str
    finished: bool

    # Optional because legacy/anonymous agent flows do not always
    # have an authenticated user. Authenticated chat routes populate
    # this field when persistence is required.
    user_id: Optional[int]
