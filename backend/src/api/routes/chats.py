import logging
import re
from datetime import datetime, timedelta, timezone
import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from pydantic import ValidationError

from src.agents.state import Cart
from src.agents.tools.cart import (
    MAX_CART_LINE_QUANTITY,
    _fetch_menu_items,
)
from src.api.dependencies import AuthenticatedSession, get_current_session
from src.api.schemas.delivery_address import (
    DELIVERY_ADDRESS_LABELS,
    merge_delivery_address_draft,
)
from src.services.chat_agent import chat_agent_service
from src.db.database import SessionLocal
from src.services.langgraph_cart import (
    load_langgraph_cart,
    persist_langgraph_cart,
)
from src.services.chat_cart import (
    add_to_cart,
    build_authoritative_unit,
    build_session_config,
    find_menu_item,
    remove_from_cart,
)


logger = logging.getLogger(__name__)

router = APIRouter()
DELIVERY_ADDRESS_DRAFT_TTL = timedelta(minutes=30)
_CHAT_ORDER_AFFIRMATIONS = {
    "yes", "yes please", "yes, please", "confirm", "confirm order", "confirmed",
    "yes, confirm", "yes, confirm the order", "proceed", "proceed with the order",
    "i confirm", "i confirm the order", "looks good", "looks good, place it",
    "that's correct", "that is correct", "correct",
}


def _looks_like_delivery_address(message: str) -> bool:
    return bool(
        re.search(r"(?<!\d)(?:\+?91[\s()-]*)?[6-9]\d(?:[\s()-]*\d){8}(?!\d)", message)
        or re.search(r"(?<!\d)[1-9]\d{5}(?!\d)", message)
        or re.search(r"\b(deliver\s+to|my\s+address|house\s+no|building\s+no|street\s+address|postal\s+code|pin\s+code)\b", message, re.I)
    )


# ------------------------------------------------------------------
# Application services
# ------------------------------------------------------------------

chatbot_agent = chat_agent_service.agent


# ------------------------------------------------------------------
# Request models
# ------------------------------------------------------------------

class ChatRequest(BaseModel):
    user_message: str = Field(
        ...,
        min_length=1,
        description="Message from the customer.",
    )
    session_id: str = Field(
        ...,
        min_length=1,
        description="Conversation session identifier.",
    )
    restaurant_name: str = Field(
        ...,
        min_length=1,
        description="Restaurant name.",
    )
    subdomain: str = Field(
        ...,
        min_length=1,
        description="Restaurant subdomain.",
    )


class ManualCartRequest(BaseModel):
    session_id: str = Field(
        ...,
        min_length=1,
        description="Conversation session identifier.",
    )
    restaurant_name: str = Field(
        ...,
        min_length=1,
        description="Restaurant name.",
    )
    subdomain: str = Field(
        ...,
        min_length=1,
        description="Restaurant subdomain.",
    )
    item_id: Optional[str] = None
    title: Optional[str] = None
    quantity: int = Field(
        default=1,
        strict=True,
        gt=0,
        le=MAX_CART_LINE_QUANTITY,
        description="Quantity to add.",
    )
    variation_id: Optional[str] = None


class ManualCartItemRequest(BaseModel):
    session_id: str = Field(
        ...,
        min_length=1,
        description="Conversation session identifier.",
    )
    restaurant_name: Optional[str] = None
    subdomain: Optional[str] = None
    item_id: Optional[str] = None
    title: Optional[str] = None
    quantity: int = Field(
        default=1,
        strict=True,
        gt=0,
        description="Quantity to remove.",
    )
    variation_id: Optional[str] = None


class ClearCartRequest(BaseModel):
    session_id: str = Field(
        ...,
        min_length=1,
        description="Conversation session identifier.",
    )
    restaurant_name: Optional[str] = None
    subdomain: Optional[str] = None


class ChatDeliveryAddressRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, max_length=200)
    restaurant_name: str = Field(min_length=1, max_length=255)
    subdomain: str = Field(min_length=1, max_length=255)
    address: dict[str, Any]


class CheckoutCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, max_length=200)
    restaurant_name: str = Field(min_length=1, max_length=255)
    subdomain: str = Field(min_length=1, max_length=255)

# ------------------------------------------------------------------
# Service compatibility aliases
# ------------------------------------------------------------------

# Keep the historical private helper names available so existing tests
# and internal callers continue to work while the implementation lives
# in the service layer.
_session_config = build_session_config
_find_menu_item = find_menu_item
_authoritative_unit = build_authoritative_unit
_add_to_cart = add_to_cart
_remove_from_cart = remove_from_cart


def _get_state_values(
    session_id: str,
    user_id: int,
    subdomain: str | None = None,
) -> dict:
    state = chat_agent_service.get_state(
        _session_config(
            session_id,
            user_id=user_id,
            subdomain=subdomain,
        )
    )

    values = getattr(state, "values", None)

    if isinstance(values, dict):
        return values

    return {}


def _clear_delivery_state(*, session_id: str, user_id: int, subdomain: str | None = None) -> None:
    chat_agent_service.update_state(
        _session_config(session_id, user_id=user_id, subdomain=subdomain),
        {
            "delivery_address": None,
            "delivery_address_draft": {},
            "delivery_address_updated_at": None,
            "delivery_address_collection_pending": False,
            "delivery_address_missing_fields": [],
            "delivery_address_review": None,
            "delivery_address_review_fingerprint": None,
            "delivery_address_checkout_key": None,
            "delivery_address_checkout_fingerprint": None,
            "order_confirmation_pending": False,
        },
    )


def _prepare_delivery_state(
    *,
    session_id: str,
    user_id: int,
    restaurant_name: str | None = None,
    subdomain: str | None = None,
) -> dict:
    """Expire abandoned drafts and isolate them from restaurant switches."""
    values = _get_state_values(session_id, user_id, subdomain=subdomain)
    pending_checkout = bool(values.get("delivery_address_checkout_fingerprint"))
    stored_subdomain = values.get("subdomain")
    stored_restaurant = values.get("restaurant_name")
    switched = bool(
        (subdomain and stored_subdomain and subdomain.strip() != stored_subdomain)
        or (restaurant_name and stored_restaurant and restaurant_name.strip() != stored_restaurant)
    )
    expired = False
    updated_at = values.get("delivery_address_updated_at")
    if isinstance(updated_at, str):
        try:
            timestamp = datetime.fromisoformat(updated_at)
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=timezone.utc)
            expired = datetime.now(timezone.utc) - timestamp > DELIVERY_ADDRESS_DRAFT_TTL
        except ValueError:
            expired = True
    if (switched or expired) and not pending_checkout:
        _clear_delivery_state(session_id=session_id, user_id=user_id, subdomain=subdomain)
        values = _get_state_values(session_id, user_id, subdomain=subdomain)
    return values


def _get_existing_cart(
    session_id: str,
    *,
    user_id: int,
    restaurant_name: Optional[str] = None,
    subdomain: Optional[str] = None,
    db=None,
) -> Cart:
    values = _get_state_values(
        session_id,
        user_id,
        subdomain=subdomain,
    )

    restaurant_name = (
        restaurant_name
        or values.get("restaurant_name")
    )

    subdomain = (
        subdomain
        or values.get("subdomain")
    )

    if restaurant_name and subdomain:
        if db is not None:
            return load_langgraph_cart(
                db,
                user_id=user_id,
                restaurant_name=restaurant_name.strip(),
                subdomain=subdomain.strip(),
                for_update=True,
            )
        with SessionLocal() as session:
            return load_langgraph_cart(
                session,
                user_id=user_id,
                restaurant_name=restaurant_name.strip(),
                subdomain=subdomain.strip(),
            )

    cart = values.get("cart")

    if isinstance(cart, Cart):
        return cart

    if isinstance(cart, dict):
        return Cart.model_validate(cart)

    return Cart(items=[])


def _persist_authenticated_cart(
    *,
    user_id: int,
    restaurant_name: str,
    subdomain: str,
    cart: Cart,
) -> None:
    with SessionLocal() as db:
        persist_langgraph_cart(
            db,
            user_id=user_id,
            restaurant_name=restaurant_name.strip(),
            subdomain=subdomain.strip(),
            cart=cart,
        )


def _infer_variation_id(
    cart: Cart,
    item_id: str,
) -> Optional[str]:
    for item in cart.items:
        if item.item_id != item_id:
            continue

        if len(item.units) != 1:
            return None

        unit = item.units[0]

        if unit.variation is not None and unit.variation.id:
            return unit.variation.id

        key_parts = str(unit.key or "").split("|", 1)

        if len(key_parts) == 2 and key_parts[1]:
            if key_parts[1] != "no_variant":
                return key_parts[1]

        return None

    return None


@router.get("/state")
def get_current_state(
    session_id: str,
    restaurant_name: Optional[str] = None,
    subdomain: Optional[str] = None,
    auth: AuthenticatedSession = Depends(get_current_session),
):
    """
    Return authenticated state with the persistent cart restored.
    """
    try:
        if not session_id or not session_id.strip():
            raise ValueError("session_id is missing.")

        prior_values = _prepare_delivery_state(
            session_id=session_id,
            user_id=auth.user.id,
            restaurant_name=restaurant_name,
            subdomain=subdomain,
        )
        if prior_values.get("delivery_address_checkout_fingerprint") and (
            (subdomain and prior_values.get("subdomain") != subdomain)
            or (restaurant_name and prior_values.get("restaurant_name") != restaurant_name)
        ):
            raise HTTPException(status_code=409, detail="An order is being reconciled for the previous restaurant. Retry it before switching.")

        state = chat_agent_service.get_state(
            _session_config(
                session_id,
                user_id=auth.user.id,
                subdomain=subdomain,
            )
        )

        values = getattr(state, "values", None)

        if isinstance(values, dict):
            restaurant_name = (
                restaurant_name
                or values.get("restaurant_name")
            )

            subdomain = (
                subdomain
                or values.get("subdomain")
            )

            if restaurant_name and subdomain:
                with SessionLocal() as db:
                    values["cart"] = load_langgraph_cart(
                        db,
                        user_id=auth.user.id,
                        restaurant_name=restaurant_name.strip(),
                        subdomain=subdomain.strip(),
                    )

                values["restaurant_name"] = restaurant_name.strip()
                values["subdomain"] = subdomain.strip()

        return state

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except HTTPException:
        raise

    except Exception:
        logger.error(
            "Failed to retrieve state for authenticated session."
        )

        raise HTTPException(
            status_code=500,
            detail="Unable to retrieve the current session state.",
        )


@router.post("/cart/add")
def manual_add_to_cart(
    request: ManualCartRequest,
    auth: AuthenticatedSession = Depends(get_current_session),
):
    try:
        if not request.session_id.strip():
            raise ValueError("session_id is missing.")

        if not request.restaurant_name.strip():
            raise ValueError("restaurant_name is required.")

        if not request.subdomain.strip():
            raise ValueError("subdomain is required.")

        if not request.item_id:
            raise ValueError("item_id is required.")

        if not request.title:
            raise ValueError("title is required.")

        prior_values = _prepare_delivery_state(
            session_id=request.session_id,
            user_id=auth.user.id,
            restaurant_name=request.restaurant_name,
            subdomain=request.subdomain,
        )
        if prior_values.get("delivery_address_checkout_fingerprint"):
            raise HTTPException(status_code=409, detail="An order is being reconciled. Retry it before changing the cart.")

        items, error = _fetch_menu_items(
            {
                "subdomain": request.subdomain.strip(),
            }
        )

        if error:
            raise ValueError(error)

        menu_item = _find_menu_item(
            items,
            request.item_id,
            request.title,
        )

        if menu_item is None:
            raise ValueError(
                "That item is not available on the current menu."
            )

        with SessionLocal() as db:
            current_cart = _get_existing_cart(
                request.session_id,
                user_id=auth.user.id,
                restaurant_name=request.restaurant_name,
                subdomain=request.subdomain,
                db=db,
            )

            variation_id = request.variation_id
            if not variation_id:
                variation_id = _infer_variation_id(current_cart, request.item_id)

            updated_cart = _add_to_cart(
                current_cart,
                menu_item,
                request.quantity,
                variation_id,
            )

            persist_langgraph_cart(
                db,
                user_id=auth.user.id,
                restaurant_name=request.restaurant_name.strip(),
                subdomain=request.subdomain.strip(),
                cart=updated_cart,
            )

        chat_agent_service.update_state(
            _session_config(
                request.session_id,
                user_id=auth.user.id,
                subdomain=request.subdomain.strip(),
            ),
            {
                "cart": updated_cart,
                "restaurant_name": request.restaurant_name.strip(),
                "subdomain": request.subdomain.strip(),
                "user_id": auth.user.id,
                "order_confirmation_pending": False,
                "delivery_address_review": None,
                "delivery_address_review_fingerprint": None,
                "finished": False,
            },
        )

        return {
            "success": True,
            "cart": updated_cart,
        }

    except HTTPException:
        raise

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except Exception:
        logger.error(
            "Unexpected error while adding item to authenticated cart."
        )

        raise HTTPException(
            status_code=500,
            detail="Unable to add the item to the cart.",
        )


@router.post("/cart/remove")
def manual_remove_from_cart(
    request: ManualCartItemRequest,
    auth: AuthenticatedSession = Depends(get_current_session),
):
    try:
        if not request.session_id.strip():
            raise ValueError("session_id is missing.")

        if not request.item_id:
            raise ValueError("item_id is required.")

        if not request.title:
            raise ValueError("title is required.")

        values = _get_state_values(
            request.session_id,
            auth.user.id,
        )

        restaurant_name = (
            request.restaurant_name
            or values.get("restaurant_name")
        )

        subdomain = (
            request.subdomain
            or values.get("subdomain")
        )

        if not restaurant_name or not subdomain:
            raise ValueError(
                "Restaurant context is required for cart removal."
            )

        prior_values = _prepare_delivery_state(
            session_id=request.session_id,
            user_id=auth.user.id,
            restaurant_name=restaurant_name,
            subdomain=subdomain,
        )
        if prior_values.get("delivery_address_checkout_fingerprint"):
            raise HTTPException(status_code=409, detail="An order is being reconciled. Retry it before changing the cart.")

        with SessionLocal() as db:
            current_cart = _get_existing_cart(
                request.session_id,
                user_id=auth.user.id,
                restaurant_name=restaurant_name,
                subdomain=subdomain,
                db=db,
            )

            variation_id = request.variation_id
            if not variation_id:
                variation_id = _infer_variation_id(current_cart, request.item_id)

            updated_cart = _remove_from_cart(
                current_cart,
                request.item_id,
                request.title,
                request.quantity,
                variation_id,
            )

            persist_langgraph_cart(
                db,
                user_id=auth.user.id,
                restaurant_name=restaurant_name.strip(),
                subdomain=subdomain.strip(),
                cart=updated_cart,
            )

        chat_agent_service.update_state(
            _session_config(
                request.session_id,
                user_id=auth.user.id,
                subdomain=subdomain.strip(),
            ),
            {
                "cart": updated_cart,
                "restaurant_name": restaurant_name.strip(),
                "subdomain": subdomain.strip(),
                "user_id": auth.user.id,
                "order_confirmation_pending": False,
                "delivery_address_review": None,
                "delivery_address_review_fingerprint": None,
                "finished": False,
            },
        )

        return {
            "success": True,
            "cart": updated_cart,
        }

    except HTTPException:
        raise

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except Exception:
        logger.error(
            "Unexpected error while removing item from authenticated cart."
        )

        raise HTTPException(
            status_code=500,
            detail="Unable to remove the item from the cart.",
        )


@router.post("/cart/clear")
def manual_clear_cart(
    request: ClearCartRequest,
    auth: AuthenticatedSession = Depends(get_current_session),
):
    try:
        if not request.session_id.strip():
            raise ValueError("session_id is missing.")

        values = _get_state_values(
            request.session_id,
            auth.user.id,
        )

        restaurant_name = (
            request.restaurant_name
            or values.get("restaurant_name")
        )

        subdomain = (
            request.subdomain
            or values.get("subdomain")
        )

        if not restaurant_name or not subdomain:
            raise ValueError(
                "Restaurant context is required to clear the cart."
            )

        prior_values = _prepare_delivery_state(
            session_id=request.session_id,
            user_id=auth.user.id,
            restaurant_name=restaurant_name,
            subdomain=subdomain,
        )
        if prior_values.get("delivery_address_checkout_fingerprint"):
            raise HTTPException(status_code=409, detail="An order is being reconciled. Retry it before changing the cart.")

        empty_cart = Cart(items=[])

        _persist_authenticated_cart(
            user_id=auth.user.id,
            restaurant_name=restaurant_name,
            subdomain=subdomain,
            cart=empty_cart,
        )

        chat_agent_service.update_state(
            _session_config(
                request.session_id,
                user_id=auth.user.id,
                subdomain=subdomain.strip(),
            ),
            {
                "cart": empty_cart,
                "restaurant_name": restaurant_name.strip(),
                "subdomain": subdomain.strip(),
                "user_id": auth.user.id,
                "order_confirmation_pending": False,
                "delivery_address_review": None,
                "delivery_address_review_fingerprint": None,
                "finished": False,
            },
        )

        return {
            "success": True,
            "cart": empty_cart,
        }

    except HTTPException:
        raise

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    except Exception:
        logger.error(
            "Unexpected error while clearing authenticated cart."
        )

        raise HTTPException(
            status_code=500,
            detail="Unable to clear the cart.",
        )


@router.patch("/delivery-address")
def update_chat_delivery_address(
    request: ChatDeliveryAddressRequest,
    auth: AuthenticatedSession = Depends(get_current_session),
):
    """Accept address form data without putting it in conversational messages."""
    if len(json.dumps(request.address, ensure_ascii=False)) > 2500:
        raise HTTPException(status_code=413, detail="Delivery details are too large.")
    try:
        prior = _prepare_delivery_state(
            session_id=request.session_id,
            user_id=auth.user.id,
            restaurant_name=request.restaurant_name,
            subdomain=request.subdomain,
        )
        if prior.get("delivery_address_checkout_fingerprint"):
            raise HTTPException(
                status_code=409,
                detail="An order is being reconciled. Retry it before changing delivery details.",
            )
        merged, missing = merge_delivery_address_draft(
            prior.get("delivery_address_draft"),
            request.address,
        )
        complete = not missing
        chat_agent_service.update_state(
            _session_config(
                request.session_id,
                user_id=auth.user.id,
                subdomain=request.subdomain.strip(),
            ),
            {
                "user_id": auth.user.id,
                "restaurant_name": request.restaurant_name.strip(),
                "subdomain": request.subdomain.strip(),
                "delivery_address_draft": merged,
                "delivery_address": merged if complete else None,
                "delivery_address_updated_at": datetime.now(timezone.utc).isoformat(),
                "delivery_address_collection_pending": not complete,
                "delivery_address_missing_fields": missing,
                "delivery_address_review": None,
                "delivery_address_review_fingerprint": None,
                "order_confirmation_pending": False,
            },
        )
        return {"complete": complete, "missing_fields": missing, "draft": merged}
    except HTTPException:
        raise
    except ValidationError as exc:
        # Pydantic's exception text contains input values; expose field names only.
        invalid_fields = sorted({
            str(error.get("loc", ["delivery details"])[0])
            for error in exc.errors(include_input=False, include_context=False)
        })
        raise HTTPException(
            status_code=422,
            detail={"message": "Review the highlighted delivery details.", "invalid_fields": invalid_fields},
        ) from None
    except Exception:
        logger.error("Unable to update authenticated chat delivery details.")
        raise HTTPException(status_code=500, detail="Unable to save delivery details.") from None



@router.post("/checkout/cancel")
def cancel_chat_checkout(
    request: CheckoutCancelRequest,
    auth: AuthenticatedSession = Depends(get_current_session),
):
    """Cancel pending conversational checkout state for the active authenticated session."""
    _clear_delivery_state(
        session_id=request.session_id,
        user_id=auth.user.id,
        subdomain=request.subdomain.strip(),
    )
    return {"cancelled": True}


@router.post("/orders")
async def chat_order(
    request: ChatRequest,
    auth: AuthenticatedSession = Depends(get_current_session),
):
    """
    Process a user message through the food-ordering agent and stream
    AI responses using Server-Sent Events (SSE).

    The authenticated user's ID is included in graph state and the
    LangGraph thread is namespaced by that user.
    """

    session_id = request.session_id.strip()
    user_message = request.user_message.strip()
    restaurant_name = request.restaurant_name.strip()
    subdomain = request.subdomain.strip()

    graph_config = _session_config(
        session_id,
        user_id=auth.user.id,
        subdomain=subdomain,
    )
    prior = _prepare_delivery_state(
        session_id=session_id,
        user_id=auth.user.id,
        restaurant_name=restaurant_name,
        subdomain=subdomain,
    )
    if prior.get("delivery_address_checkout_fingerprint") and (
        prior.get("restaurant_name") != restaurant_name
        or prior.get("subdomain") != subdomain
    ):
        raise HTTPException(
            status_code=409,
            detail="An order is being reconciled for the previous restaurant. Retry it before switching.",
        )
    if prior.get("delivery_address_collection_pending"):
        event = {
            "type": "delivery_address_request",
            "missing_fields": prior.get("delivery_address_missing_fields") or [],
        }
        return StreamingResponse(
            iter([f"data: {json.dumps(event)}\n\n", "data: [DONE]\n\n"]),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    if prior.get("delivery_address_review") and user_message.casefold() not in _CHAT_ORDER_AFFIRMATIONS:
        event = {
            "type": "AIMessage",
            "content": "Use Edit delivery details to make a correction, or confirm the reviewed order below.",
        }
        return StreamingResponse(
            iter([f"data: {json.dumps(event)}\n\n", "data: [DONE]\n\n"]),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    if _looks_like_delivery_address(user_message):
        missing = list(DELIVERY_ADDRESS_LABELS)
        chat_agent_service.update_state(
            graph_config,
            {
                "user_id": auth.user.id,
                "restaurant_name": restaurant_name,
                "subdomain": subdomain,
                "delivery_address_draft": {},
                "delivery_address": None,
                "delivery_address_updated_at": datetime.now(timezone.utc).isoformat(),
                "delivery_address_collection_pending": True,
                "delivery_address_missing_fields": missing,
            },
        )
        event = {"type": "delivery_address_request", "missing_fields": missing}
        return StreamingResponse(
            iter([f"data: {json.dumps(event)}\n\n", "data: [DONE]\n\n"]),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )
    message_timestamp = datetime.now(timezone.utc)

    def generate_sse():
        yield from chat_agent_service.stream_response(
            user_message=user_message,
            restaurant_name=restaurant_name,
            subdomain=subdomain,
            user_id=auth.user.id,
            graph_config=graph_config,
            message_timestamp=message_timestamp,
            agent=chatbot_agent,
        )

    return StreamingResponse(
        generate_sse(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )
