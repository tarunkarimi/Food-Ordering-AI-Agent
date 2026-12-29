"""Authenticated restaurant favorites and verified reviews."""

from urllib.parse import quote

import requests
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.api.dependencies import AuthenticatedSession, get_current_session
from src.configs.config import config
from src.db.database import get_db
from src.db.models import OrderHistory, RestaurantFavorite, RestaurantReview


router = APIRouter()
_REVIEWABLE_ORDER_STATUSES = {"completed", "delivered"}


class ReviewCreate(BaseModel):
    """Customer review input, tied to an eligible order."""

    order_id: str = Field(min_length=1, max_length=255)
    rating: int = Field(ge=1, le=5)
    review_text: str = Field(min_length=1, max_length=1000)


def _resolve_restaurant(subdomain: str, *, require_restaurant_business: bool = False) -> dict:
    """Resolve a live catalog tenant before persisting customer engagement."""
    url = (
        f"{config.MENU_BACKEND_URL.rstrip('/')}/restaurants/"
        f"{quote(subdomain, safe='')}"
    )
    try:
        response = requests.get(
            url,
            timeout=config.DOWNSTREAM_REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Restaurant information could not be verified. Please try again.",
        ) from exc

    if response.status_code == status.HTTP_404_NOT_FOUND:
        raise HTTPException(status_code=404, detail="Restaurant was not found.")
    if not response.ok:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Restaurant information could not be verified. Please try again.",
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Restaurant information could not be verified. Please try again.",
        ) from exc

    name = data.get("name") if isinstance(data, dict) else None
    if not isinstance(name, str) or not name.strip() or data.get("subdomain") != subdomain:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Restaurant information could not be verified. Please try again.",
        )
    business_type = str(data.get("business_type") or "restaurant").strip().casefold()
    if require_restaurant_business and business_type != "restaurant":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only restaurants can be saved to Favorites.",
        )
    cuisine_types = [
        str(value).strip()
        for value in (data.get("cuisine_types") or [])
        if str(value).strip()
        and str(value).strip().casefold()
        not in {"grocery", "restaurant", "synthetic", "supermarket", "convenience"}
    ]
    return {
        "name": name.strip(),
        "business_type": business_type or "restaurant",
        "cuisine_types": cuisine_types,
        "city": data.get("city"),
        "locality": data.get("locality"),
        "listing_type": data.get("listing_type"),
        "item_count": data.get("item_count"),
        "average_rating": data.get("average_rating"),
        "delivery_estimate_minutes": data.get("delivery_estimate_minutes"),
        "delivery_available": data.get("delivery_available"),
        "menu_price_min": data.get("menu_price_min"),
        "latitude": data.get("latitude"),
        "longitude": data.get("longitude"),
    }


def _restaurant_name(subdomain: str) -> str:
    """Resolve a real restaurant name (reviews and legacy callers)."""
    return _resolve_restaurant(subdomain)["name"]


def _serialize_favorite(
    favorite: RestaurantFavorite,
    catalog: dict | None = None,
) -> dict:
    payload = {
        "subdomain": favorite.restaurant_subdomain,
        "name": favorite.restaurant_name,
        "created_at": favorite.created_at,
        "available": catalog is not None,
    }
    if catalog:
        payload.update(
            {
                "name": catalog["name"] or favorite.restaurant_name,
                "business_type": catalog.get("business_type") or "restaurant",
                "cuisine_types": catalog.get("cuisine_types") or [],
                "city": catalog.get("city"),
                "locality": catalog.get("locality"),
                "listing_type": catalog.get("listing_type"),
                "item_count": catalog.get("item_count"),
                "average_rating": catalog.get("average_rating"),
                "delivery_estimate_minutes": catalog.get("delivery_estimate_minutes"),
                "delivery_available": catalog.get("delivery_available"),
                "menu_price_min": catalog.get("menu_price_min"),
                "latitude": catalog.get("latitude"),
                "longitude": catalog.get("longitude"),
            }
        )
    return payload


def _serialize_review(review: RestaurantReview) -> dict:
    return {
        "id": review.id,
        "order_id": review.order_id,
        "rating": review.rating,
        "review_text": review.review_text,
        "created_at": review.created_at,
        "verified_purchase": True,
    }


@router.get("/favorites")
def list_favorites(
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict:
    favorites = db.scalars(
        select(RestaurantFavorite)
        .where(RestaurantFavorite.user_id == auth.user.id)
        .order_by(RestaurantFavorite.created_at.desc(), RestaurantFavorite.id.desc())
    ).all()
    serialized = []
    for item in favorites:
        catalog = None
        try:
            catalog = _resolve_restaurant(item.restaurant_subdomain)
        except HTTPException:
            catalog = None
        serialized.append(_serialize_favorite(item, catalog))
    return {"favorites": serialized}


@router.put("/favorites/{subdomain}")
def save_favorite(
    subdomain: str = Path(min_length=1, max_length=255),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict:
    catalog = _resolve_restaurant(subdomain, require_restaurant_business=True)
    restaurant_name = catalog["name"]
    favorite = db.scalar(
        select(RestaurantFavorite).where(
            RestaurantFavorite.user_id == auth.user.id,
            RestaurantFavorite.restaurant_subdomain == subdomain,
        )
    )
    if favorite is None:
        favorite = RestaurantFavorite(
            user_id=auth.user.id,
            restaurant_subdomain=subdomain,
            restaurant_name=restaurant_name,
        )
        db.add(favorite)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            favorite = db.scalar(
                select(RestaurantFavorite).where(
                    RestaurantFavorite.user_id == auth.user.id,
                    RestaurantFavorite.restaurant_subdomain == subdomain,
                )
            )
            if favorite is None:
                raise
    elif favorite.restaurant_name != restaurant_name:
        favorite.restaurant_name = restaurant_name
        db.commit()
    db.refresh(favorite)
    return {"favorite": _serialize_favorite(favorite, catalog)}


@router.delete("/favorites/{subdomain}", status_code=status.HTTP_204_NO_CONTENT)
def remove_favorite(
    subdomain: str = Path(min_length=1, max_length=255),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> None:
    favorite = db.scalar(
        select(RestaurantFavorite).where(
            RestaurantFavorite.user_id == auth.user.id,
            RestaurantFavorite.restaurant_subdomain == subdomain,
        )
    )
    if favorite is not None:
        db.delete(favorite)
        db.commit()


@router.get("/{subdomain}/reviews")
def list_restaurant_reviews(
    subdomain: str = Path(min_length=1, max_length=255),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict:
    _restaurant_name(subdomain)
    reviews = db.scalars(
        select(RestaurantReview)
        .where(RestaurantReview.restaurant_subdomain == subdomain)
        .order_by(RestaurantReview.created_at.desc(), RestaurantReview.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    total, average = db.execute(
        select(func.count(RestaurantReview.id), func.avg(RestaurantReview.rating))
        .where(RestaurantReview.restaurant_subdomain == subdomain)
    ).one()
    reviewed_order_ids = select(RestaurantReview.order_id).where(
        RestaurantReview.user_id == auth.user.id
    )
    eligible_orders = db.scalars(
        select(OrderHistory)
        .where(
            OrderHistory.user_id == auth.user.id,
            OrderHistory.subdomain == subdomain,
            func.lower(OrderHistory.status).in_(_REVIEWABLE_ORDER_STATUSES),
            OrderHistory.order_id.not_in(reviewed_order_ids),
        )
        .order_by(OrderHistory.created_at.desc(), OrderHistory.id.desc())
    ).all()
    return {
        "subdomain": subdomain,
        "reviews": [_serialize_review(review) for review in reviews],
        "total": total,
        "average_rating": round(float(average), 1) if average is not None else None,
        "eligible_orders": [
            {
                "order_id": order.order_id,
                "created_at": order.created_at,
            }
            for order in eligible_orders
        ],
        "limit": limit,
        "offset": offset,
    }


@router.post("/{subdomain}/reviews", status_code=status.HTTP_201_CREATED)
def create_restaurant_review(
    payload: ReviewCreate,
    subdomain: str = Path(min_length=1, max_length=255),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict:
    _restaurant_name(subdomain)
    review_text = payload.review_text.strip()
    if not review_text:
        raise HTTPException(status_code=422, detail="Review text cannot be blank.")

    order = db.scalar(
        select(OrderHistory).where(
            OrderHistory.user_id == auth.user.id,
            OrderHistory.order_id == payload.order_id.strip(),
        )
    )
    if order is None or order.subdomain != subdomain:
        raise HTTPException(
            status_code=404,
            detail="A matching order for this restaurant was not found.",
        )
    if order.status.casefold() not in _REVIEWABLE_ORDER_STATUSES:
        raise HTTPException(
            status_code=409,
            detail="Reviews are available after an order is completed or delivered.",
        )

    review = RestaurantReview(
        user_id=auth.user.id,
        order_id=order.order_id,
        restaurant_subdomain=subdomain,
        rating=payload.rating,
        review_text=review_text,
    )
    db.add(review)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="This order has already been reviewed.",
        ) from exc
    db.refresh(review)
    return {"review": _serialize_review(review)}
