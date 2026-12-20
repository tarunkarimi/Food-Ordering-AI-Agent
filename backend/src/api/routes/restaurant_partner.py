"""Authenticated restaurant-owner and staff management APIs."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from src.api.dependencies import AuthenticatedSession, get_current_session
from src.db.database import get_db
from src.db.models import Promotion, PromotionRedemption, User
from src.db.models.operations import UserRoleAssignment
from src.services.restaurant_partner import access, get_restaurant, item_payload, require_access, slugify, sync_catalog, update_inventory
from src.services.promotions import PromotionAdminPrincipal, PromotionError, create_promotion_campaign, set_promotion_active, update_promotion_campaign

router = APIRouter()


class RestaurantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=255)
    subdomain: str | None = Field(default=None, max_length=120)
    description: str | None = None
    cuisine_types: list[str] = Field(default_factory=list, max_length=12)
    phone: str | None = None
    contact_email: str | None = None
    address: str | None = None
    locality: str | None = None
    postal_code: str | None = None
    business_type: Literal["restaurant", "grocery", "supermarket", "convenience"] = "restaurant"


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=2, max_length=255)
    description: str | None = None
    cuisine_types: list[str] | None = None
    phone: str | None = None
    contact_email: str | None = None
    address: str | None = None
    locality: str | None = None
    postal_code: str | None = None
    logo_url: str | None = None
    cover_image_url: str | None = None
    operational_status: Literal["onboarding", "pending_review", "active", "suspended", "closed"] | None = None
    verification_status: Literal["pending", "approved", "rejected"] | None = None
    accepting_orders: bool | None = None
    temporary_closure_reason: str | None = None
    business_type: Literal["restaurant", "grocery", "supermarket", "convenience"] | None = None


class CategoryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=160)
    display_order: int = 0
    is_active: bool = True
    parent_id: int | None = Field(default=None, ge=1)


class ItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(default=None, max_length=255)
    category_id: int
    title: str = Field(min_length=1, max_length=500)
    description: str | None = None
    price: Decimal = Field(ge=0)
    is_available: bool = True
    is_vegetarian: bool | None = None
    dietary_tags: list[str] = Field(default_factory=list)
    image_url: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    display_order: int = 0
    is_featured: bool = False
    brand_id: int | None = Field(default=None, ge=1)
    unit_label: str | None = Field(default=None, max_length=40)
    unit_quantity: Decimal | None = Field(default=None, gt=0)
    substitution_policy: Literal["allow_any", "ask_customer", "reject"] = "ask_customer"


class BrandInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=160)
    image_url: str | None = None


class VariantInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=160)
    sku: str | None = Field(default=None, max_length=120)
    price: Decimal = Field(ge=0)
    attributes: dict[str, Any] = Field(default_factory=dict)
    is_available: bool = True


class InventoryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    delta: int
    reason: str = Field(min_length=1, max_length=255)


class StaffInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str
    role: Literal["restaurant_manager", "restaurant_menu_editor", "restaurant_analyst"]


class PromotionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=3, max_length=64)
    description: str = Field(min_length=1, max_length=5000)
    promotion_type: Literal["percentage", "flat", "free_delivery"]
    amount: Decimal = Field(ge=0)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    min_order_value: Decimal = Field(default=Decimal("0.00"), ge=0)
    max_discount: Decimal | None = Field(default=None, ge=0)
    max_redemptions: int | None = Field(default=None, gt=0)
    per_customer_limit: int | None = Field(default=None, gt=0)
    first_order_only: bool = False
    is_active: bool = False


class ScheduleEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day_of_week: int = Field(ge=0, le=6)
    opens_at: str | None = None
    closes_at: str | None = None
    is_closed: bool = False


class AvailabilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accepting_orders: bool
    temporary_closure_reason: str | None = Field(default=None, max_length=500)
    schedules: list[ScheduleEntry] = Field(default_factory=list, max_length=7)


def _forbidden(exc: Exception) -> None:
    raise HTTPException(status_code=403, detail=str(exc)) from exc


def _restaurant_or_404(db: Session, subdomain: str) -> Any:
    row = get_restaurant(db, subdomain)
    if row is None:
        raise HTTPException(status_code=404, detail="Restaurant not found.")
    return row


@router.get("/restaurants")
def list_partner_restaurants(auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    rows = db.execute(text("""
        SELECT r.* FROM menu_backend.restaurants r JOIN user_role_assignments a ON a.restaurant_subdomain=r.subdomain
        WHERE a.user_id=:u AND a.is_active AND a.role IN ('restaurant_partner','restaurant_owner','restaurant_manager','restaurant_menu_editor','restaurant_analyst')
        ORDER BY r.name
    """), {"u": auth.user.id}).mappings().all()
    return {"restaurants": [dict(row) for row in rows]}


@router.post("/restaurants", status_code=status.HTTP_201_CREATED)
def create_restaurant(request: RestaurantCreate, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    slug = slugify(request.subdomain or request.name)
    if get_restaurant(db, slug):
        raise HTTPException(status_code=409, detail="That restaurant subdomain is already registered.")
    try:
        db.execute(text("""INSERT INTO menu_backend.restaurants (subdomain,name,description,cuisine_types,phone,contact_email,address,locality,postal_code,owner_user_id,operational_status,verification_status,listing_type,business_type) VALUES (:s,:n,:d,:c,:p,:e,:a,:l,:pc,:u,'pending_review','pending','local_fixture',:bt)"""), {"s":slug, "n":request.name.strip(), "d":request.description, "c":request.cuisine_types, "p":request.phone, "e":request.contact_email, "a":request.address, "l":request.locality, "pc":request.postal_code, "u":auth.user.id, "bt":request.business_type})
        db.add_all([
            UserRoleAssignment(user_id=auth.user.id, role="restaurant_owner", restaurant_subdomain=slug, assigned_by_user_id=auth.user.id),
            UserRoleAssignment(user_id=auth.user.id, role="restaurant_partner", restaurant_subdomain=slug, assigned_by_user_id=auth.user.id),
        ])
        db.execute(text("INSERT INTO menu_backend.restaurant_catalogs (subdomain,restaurant_name,catalog_json) VALUES (:s,:n,'{\"items\":[]}'::jsonb)"), {"s":slug,"n":request.name.strip()})
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail="Restaurant could not be registered.")
    return dict(_restaurant_or_404(db, slug))


@router.get("/restaurants/{subdomain}")
def partner_restaurant(subdomain: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="profile")
    except PermissionError as exc: _forbidden(exc)
    return dict(_restaurant_or_404(db, subdomain))


@router.patch("/restaurants/{subdomain}")
def update_restaurant(subdomain: str, request: ProfileUpdate, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: role = require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="profile")
    except PermissionError as exc: _forbidden(exc)
    if role not in {"restaurant_owner", "restaurant_partner", "administrator"} and (request.operational_status or request.verification_status or request.business_type):
        raise HTTPException(status_code=403, detail="Only owners can change restaurant status.")
    _restaurant_or_404(db, subdomain)
    values = request.model_dump(exclude_unset=True)
    if not values: return dict(_restaurant_or_404(db, subdomain))
    assignments = ", ".join(f"{key}=:{key}" for key in values)
    values["s"] = subdomain
    db.execute(text(f"UPDATE menu_backend.restaurants SET {assignments}, updated_at=now() WHERE subdomain=:s"), values)
    db.commit()
    return dict(_restaurant_or_404(db, subdomain))


@router.get("/restaurants/{subdomain}/categories")
def categories(subdomain: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    return {"categories": [dict(x) for x in db.execute(text("SELECT * FROM menu_backend.restaurant_categories WHERE restaurant_subdomain=:s ORDER BY display_order,id"), {"s":subdomain}).mappings().all()]}


@router.post("/restaurants/{subdomain}/categories", status_code=201)
def add_category(subdomain: str, request: CategoryInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    try:
        if request.parent_id is not None and not db.execute(text("SELECT 1 FROM menu_backend.restaurant_categories WHERE id=:id AND restaurant_subdomain=:s"), {"id":request.parent_id,"s":subdomain}).first():
            raise HTTPException(status_code=422, detail="Parent category does not belong to this store.")
        row = db.execute(text("INSERT INTO menu_backend.restaurant_categories (restaurant_subdomain,name,parent_id,display_order,is_active) VALUES (:s,:n,:p,:o,:a) RETURNING *"), {"s":subdomain,"n":request.name.strip(),"p":request.parent_id,"o":request.display_order,"a":request.is_active}).mappings().one()
        sync_catalog(db, subdomain); db.commit(); return dict(row)
    except Exception as exc:
        db.rollback(); raise HTTPException(status_code=409, detail="Category name already exists or is invalid.") from exc


@router.patch("/restaurants/{subdomain}/categories/{category_id}")
def edit_category(subdomain: str, category_id: int, request: CategoryInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    if request.parent_id == category_id or (request.parent_id is not None and not db.execute(text("SELECT 1 FROM menu_backend.restaurant_categories WHERE id=:id AND restaurant_subdomain=:s"), {"id":request.parent_id,"s":subdomain}).first()):
        raise HTTPException(status_code=422, detail="Parent category is invalid.")
    row = db.execute(text("UPDATE menu_backend.restaurant_categories SET name=:n,parent_id=:p,display_order=:o,is_active=:a WHERE id=:id AND restaurant_subdomain=:s RETURNING *"), {"n":request.name.strip(),"p":request.parent_id,"o":request.display_order,"a":request.is_active,"id":category_id,"s":subdomain}).mappings().first()
    if not row: raise HTTPException(status_code=404, detail="Category not found.")
    sync_catalog(db, subdomain); db.commit(); return dict(row)


@router.delete("/restaurants/{subdomain}/categories/{category_id}")
def delete_category(subdomain: str, category_id: int, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    try:
        result = db.execute(text("DELETE FROM menu_backend.restaurant_categories WHERE id=:id AND restaurant_subdomain=:s"), {"id":category_id,"s":subdomain})
        if result.rowcount != 1: raise HTTPException(status_code=404, detail="Category not found.")
        sync_catalog(db, subdomain); db.commit(); return {"deleted": True}
    except HTTPException: db.rollback(); raise
    except Exception as exc: db.rollback(); raise HTTPException(status_code=409, detail="Remove or reassign menu items before deleting this category.") from exc


@router.get("/restaurants/{subdomain}/items")
def items(subdomain: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    return {"items": [item_payload(x) for x in db.execute(text("SELECT * FROM menu_backend.menu_items WHERE restaurant_subdomain=:s ORDER BY display_order,id"), {"s":subdomain}).mappings().all()]}


@router.post("/restaurants/{subdomain}/items", status_code=201)
def add_item(subdomain: str, request: ItemInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    category = db.execute(text("SELECT 1 FROM menu_backend.restaurant_categories WHERE id=:id AND restaurant_subdomain=:s"), {"id":request.category_id,"s":subdomain}).first()
    if not category: raise HTTPException(status_code=422, detail="Category does not belong to this restaurant.")
    item_id = request.id or f"{subdomain}-{slugify(request.title)}"
    try:
        row = db.execute(text("""INSERT INTO menu_backend.menu_items (id,restaurant_subdomain,category_id,title,description,price,is_available,is_vegetarian,dietary_tags,image_url,attributes,display_order,is_featured,brand_id,unit_label,unit_quantity,substitution_policy) VALUES (:id,:s,:c,:t,:d,:p,:a,:v,:tags,:img,CAST(:attrs AS jsonb),:o,:f,:brand,:unit,:qty,:sub) RETURNING *"""), {"id":item_id,"s":subdomain,"c":request.category_id,"t":request.title.strip(),"d":request.description,"p":request.price,"a":request.is_available,"v":request.is_vegetarian,"tags":request.dietary_tags,"img":request.image_url,"attrs":json.dumps(request.attributes),"o":request.display_order,"f":request.is_featured,"brand":request.brand_id,"unit":request.unit_label,"qty":request.unit_quantity,"sub":request.substitution_policy}).mappings().one()
        sync_catalog(db, subdomain); db.commit(); return item_payload(row)
    except Exception as exc: db.rollback(); raise HTTPException(status_code=409, detail="Menu item ID already exists or is invalid.") from exc


@router.patch("/restaurants/{subdomain}/items/{item_id}")
def edit_item(subdomain: str, item_id: str, request: ItemInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    category = db.execute(text("SELECT 1 FROM menu_backend.restaurant_categories WHERE id=:id AND restaurant_subdomain=:s"), {"id":request.category_id,"s":subdomain}).first()
    if not category: raise HTTPException(status_code=422, detail="Category does not belong to this restaurant.")
    row = db.execute(text("""UPDATE menu_backend.menu_items SET category_id=:c,title=:t,description=:d,price=:p,is_available=:a,is_vegetarian=:v,dietary_tags=:tags,image_url=:img,attributes=CAST(:attrs AS jsonb),display_order=:o,is_featured=:f,brand_id=:brand,unit_label=:unit,unit_quantity=:qty,substitution_policy=:sub WHERE id=:i AND restaurant_subdomain=:s RETURNING *"""), {"c":request.category_id,"t":request.title.strip(),"d":request.description,"p":request.price,"a":request.is_available,"v":request.is_vegetarian,"tags":request.dietary_tags,"img":request.image_url,"attrs":json.dumps(request.attributes),"o":request.display_order,"f":request.is_featured,"brand":request.brand_id,"unit":request.unit_label,"qty":request.unit_quantity,"sub":request.substitution_policy,"i":item_id,"s":subdomain}).mappings().first()
    if not row: raise HTTPException(status_code=404, detail="Menu item not found.")
    sync_catalog(db, subdomain); db.commit(); return item_payload(row)


@router.delete("/restaurants/{subdomain}/items/{item_id}")
def delete_item(subdomain: str, item_id: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    result = db.execute(text("DELETE FROM menu_backend.menu_items WHERE id=:i AND restaurant_subdomain=:s"), {"i":item_id,"s":subdomain})
    if result.rowcount != 1: raise HTTPException(status_code=404, detail="Menu item not found.")
    sync_catalog(db, subdomain); db.commit(); return {"deleted": True}


@router.get("/restaurants/{subdomain}/brands")
def brands(subdomain: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    rows = db.execute(text("SELECT * FROM menu_backend.brands WHERE restaurant_subdomain=:s ORDER BY name"), {"s": subdomain}).mappings().all()
    return {"brands": [dict(row) for row in rows]}


@router.post("/restaurants/{subdomain}/brands", status_code=201)
def add_brand(subdomain: str, request: BrandInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    try:
        row = db.execute(text("INSERT INTO menu_backend.brands (restaurant_subdomain,name,image_url) VALUES (:s,:n,:u) RETURNING *"), {"s": subdomain, "n": request.name.strip(), "u": request.image_url}).mappings().one()
        db.commit()
        return dict(row)
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Brand already exists or is invalid.") from exc


@router.patch("/restaurants/{subdomain}/brands/{brand_id}")
def edit_brand(subdomain: str, brand_id: int, request: BrandInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    row = db.execute(text("UPDATE menu_backend.brands SET name=:n,image_url=:u WHERE id=:id AND restaurant_subdomain=:s RETURNING *"), {"n": request.name.strip(), "u": request.image_url, "id": brand_id, "s": subdomain}).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Brand not found.")
    db.commit()
    return dict(row)


@router.delete("/restaurants/{subdomain}/brands/{brand_id}")
def delete_brand(subdomain: str, brand_id: int, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    result = db.execute(text("DELETE FROM menu_backend.brands WHERE id=:id AND restaurant_subdomain=:s"), {"id": brand_id, "s": subdomain})
    if result.rowcount != 1:
        raise HTTPException(status_code=404, detail="Brand not found.")
    db.commit()
    return {"deleted": True}


@router.get("/restaurants/{subdomain}/items/{item_id}/variants")
def variants(subdomain: str, item_id: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    rows = db.execute(text("SELECT * FROM menu_backend.product_variants WHERE restaurant_subdomain=:s AND item_id=:i ORDER BY id"), {"s": subdomain, "i": item_id}).mappings().all()
    return {"variants": [dict(row) for row in rows]}


@router.post("/restaurants/{subdomain}/items/{item_id}/variants", status_code=201)
def add_variant(subdomain: str, item_id: str, request: VariantInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    if not db.execute(text("SELECT 1 FROM menu_backend.menu_items WHERE id=:i AND restaurant_subdomain=:s"), {"i": item_id, "s": subdomain}).first():
        raise HTTPException(status_code=404, detail="Menu item not found.")
    try:
        row = db.execute(text("INSERT INTO menu_backend.product_variants (restaurant_subdomain,item_id,name,sku,price,attributes,is_available) VALUES (:s,:i,:n,:sku,:p,CAST(:a AS jsonb),:available) RETURNING *"), {"s": subdomain, "i": item_id, "n": request.name.strip(), "sku": request.sku, "p": request.price, "a": json.dumps(request.attributes), "available": request.is_available}).mappings().one()
        sync_catalog(db, subdomain); db.commit(); return dict(row)
    except Exception as exc:
        db.rollback(); raise HTTPException(status_code=409, detail="Variant already exists or is invalid.") from exc


@router.patch("/restaurants/{subdomain}/items/{item_id}/variants/{variant_id}")
def edit_variant(subdomain: str, item_id: str, variant_id: int, request: VariantInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    row = db.execute(text("UPDATE menu_backend.product_variants SET name=:n,sku=:sku,price=:p,attributes=CAST(:a AS jsonb),is_available=:available WHERE id=:id AND item_id=:i AND restaurant_subdomain=:s RETURNING *"), {"n": request.name.strip(), "sku": request.sku, "p": request.price, "a": json.dumps(request.attributes), "available": request.is_available, "id": variant_id, "i": item_id, "s": subdomain}).mappings().first()
    if not row: raise HTTPException(status_code=404, detail="Variant not found.")
    sync_catalog(db, subdomain); db.commit(); return dict(row)


@router.delete("/restaurants/{subdomain}/items/{item_id}/variants/{variant_id}")
def delete_variant(subdomain: str, item_id: str, variant_id: int, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="menu")
    except PermissionError as exc: _forbidden(exc)
    result = db.execute(text("DELETE FROM menu_backend.product_variants WHERE id=:id AND item_id=:i AND restaurant_subdomain=:s"), {"id": variant_id, "i": item_id, "s": subdomain})
    if result.rowcount != 1: raise HTTPException(status_code=404, detail="Variant not found.")
    sync_catalog(db, subdomain); db.commit(); return {"deleted": True}


@router.get("/restaurants/{subdomain}/inventory")
def inventory(subdomain: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="inventory")
    except PermissionError as exc: _forbidden(exc)
    return {"inventory": [dict(x) for x in db.execute(text("SELECT i.*,m.title FROM menu_backend.inventory_items i JOIN menu_backend.menu_items m ON m.id=i.item_id WHERE i.restaurant_subdomain=:s ORDER BY m.title"), {"s":subdomain}).mappings().all()]}


@router.get("/restaurants/{subdomain}/availability")
def availability(subdomain: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="availability")
    except PermissionError as exc: _forbidden(exc)
    restaurant = _restaurant_or_404(db, subdomain)
    schedules = db.execute(text("SELECT day_of_week,opens_at,closes_at,is_closed FROM menu_backend.restaurant_operating_hours WHERE restaurant_subdomain=:s ORDER BY day_of_week"), {"s":subdomain}).mappings().all()
    closures = db.execute(text("SELECT id,starts_at,ends_at,reason FROM menu_backend.restaurant_closures WHERE restaurant_subdomain=:s AND ends_at >= now() ORDER BY starts_at"), {"s":subdomain}).mappings().all()
    return {"accepting_orders": restaurant["accepting_orders"], "temporary_closure_reason": restaurant["temporary_closure_reason"], "schedules": [dict(x) for x in schedules], "closures": [dict(x) for x in closures]}


@router.put("/restaurants/{subdomain}/availability")
def update_availability(subdomain: str, request: AvailabilityInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="availability")
    except PermissionError as exc: _forbidden(exc)
    try:
        db.execute(text("UPDATE menu_backend.restaurants SET accepting_orders=:a, temporary_closure_reason=:r, updated_at=now() WHERE subdomain=:s"), {"a":request.accepting_orders,"r":request.temporary_closure_reason,"s":subdomain})
        db.execute(text("DELETE FROM menu_backend.restaurant_operating_hours WHERE restaurant_subdomain=:s"), {"s":subdomain})
        for entry in request.schedules:
            if not entry.is_closed and (not entry.opens_at or not entry.closes_at):
                raise ValueError("Open days require both opening and closing times.")
            db.execute(text("INSERT INTO menu_backend.restaurant_operating_hours (restaurant_subdomain,day_of_week,opens_at,closes_at,is_closed) VALUES (:s,:d,:o,:c,:closed)"), {"s":subdomain,"d":entry.day_of_week,"o":entry.opens_at,"c":entry.closes_at,"closed":entry.is_closed})
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail="The operating schedule is invalid.") from exc
    return availability(subdomain, auth, db)


@router.post("/restaurants/{subdomain}/inventory/{item_id}/adjust")
def adjust_inventory(subdomain: str, item_id: str, request: InventoryInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="inventory")
    except PermissionError as exc: _forbidden(exc)
    if request.delta == 0:
        raise HTTPException(status_code=422, detail="Inventory adjustment cannot be zero.")
    try:
        value = update_inventory(db, subdomain=subdomain, item_id=item_id, actor_user_id=auth.user.id, delta=request.delta, reason=request.reason)
        sync_catalog(db, subdomain); db.commit(); return value
    except ValueError as exc: db.rollback(); raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/restaurants/{subdomain}/staff")
def staff(subdomain: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="staff")
    except PermissionError as exc: _forbidden(exc)
    rows = db.execute(text("SELECT a.id,a.role,a.is_active,a.created_at,u.id AS user_id,u.email FROM user_role_assignments a JOIN users u ON u.id=a.user_id WHERE a.restaurant_subdomain=:s ORDER BY u.email,a.role"), {"s":subdomain}).mappings().all()
    return {"staff": [dict(x) for x in rows]}


@router.post("/restaurants/{subdomain}/staff", status_code=201)
def add_staff(subdomain: str, request: StaffInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try:
        role = require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="staff")
    except PermissionError as exc: _forbidden(exc)
    user = db.scalar(select(User).where(func.lower(User.email) == request.email.strip().lower()))
    if not user: raise HTTPException(status_code=404, detail="User account not found.")
    try:
        db.add(UserRoleAssignment(user_id=user.id, role=request.role, restaurant_subdomain=subdomain, assigned_by_user_id=auth.user.id)); db.commit()
    except Exception as exc: db.rollback(); raise HTTPException(status_code=409, detail="That staff role already exists.") from exc
    return {"user_id": user.id, "email": user.email, "role": request.role, "restaurant_subdomain": subdomain}


@router.patch("/restaurants/{subdomain}/staff/{assignment_id}")
def update_staff(subdomain: str, assignment_id: int, request: StaffInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="staff")
    except PermissionError as exc: _forbidden(exc)
    row = db.execute(text("UPDATE user_role_assignments SET role=:role WHERE id=:id AND restaurant_subdomain=:s AND role IN ('restaurant_manager','restaurant_menu_editor','restaurant_analyst') RETURNING id,role,user_id"), {"role": request.role, "id": assignment_id, "s": subdomain}).mappings().first()
    if not row: raise HTTPException(status_code=404, detail="Staff assignment not found.")
    db.commit(); return dict(row)


@router.delete("/restaurants/{subdomain}/staff/{assignment_id}")
def remove_staff(subdomain: str, assignment_id: int, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="staff")
    except PermissionError as exc: _forbidden(exc)
    result = db.execute(text("DELETE FROM user_role_assignments WHERE id=:id AND restaurant_subdomain=:s AND role IN ('restaurant_manager','restaurant_menu_editor','restaurant_analyst')"), {"id": assignment_id, "s": subdomain})
    if result.rowcount != 1: raise HTTPException(status_code=404, detail="Staff assignment not found.")
    db.commit(); return {"deleted": True}


@router.get("/restaurants/{subdomain}/promotions")
def promotions(subdomain: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="promotions")
    except PermissionError as exc: _forbidden(exc)
    return {"promotions": [{"id":p.id,"code":p.code,"description":p.description,"promotion_type":p.promotion_type,"amount":str(p.amount),"is_active":p.is_active,"starts_at":p.starts_at,"ends_at":p.ends_at} for p in db.scalars(select(Promotion).where(Promotion.owner_type=="restaurant", Promotion.restaurant_subdomain==subdomain).order_by(Promotion.created_at.desc())).all()]}


@router.post("/restaurants/{subdomain}/promotions", status_code=201)
def add_promotion(subdomain: str, request: PromotionInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="promotions")
    except PermissionError as exc: _forbidden(exc)
    principal = PromotionAdminPrincipal(user_id=auth.user.id, permissions=frozenset({"promotion:manage"}))
    try:
        promotion = create_promotion_campaign(db, principal=principal, owner_type="restaurant", restaurant_subdomain=subdomain, **request.model_dump(), commit=True)
    except PromotionError as exc:
        db.rollback(); raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc
    return {"id": promotion.id, "code": promotion.code, "is_active": promotion.is_active, "restaurant_subdomain": subdomain}


@router.patch("/restaurants/{subdomain}/promotions/{promotion_id}")
def edit_promotion(subdomain: str, promotion_id: int, request: PromotionInput, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="promotions")
    except PermissionError as exc: _forbidden(exc)
    if db.scalar(select(Promotion.id).where(Promotion.id == promotion_id, Promotion.restaurant_subdomain == subdomain)) is None:
        raise HTTPException(status_code=404, detail="Promotion not found.")
    try:
        promotion = update_promotion_campaign(db, principal=PromotionAdminPrincipal(user_id=auth.user.id, permissions=frozenset({"promotion:manage"})), promotion_id=promotion_id, changes=request.model_dump(exclude={"is_active"}), commit=True)
    except PromotionError as exc:
        db.rollback(); raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc
    return {"id": promotion.id, "code": promotion.code, "is_active": promotion.is_active}


@router.patch("/restaurants/{subdomain}/promotions/{promotion_id}/activation")
def activate_promotion(subdomain: str, promotion_id: int, is_active: bool, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="promotions")
    except PermissionError as exc: _forbidden(exc)
    if db.scalar(select(Promotion.id).where(Promotion.id == promotion_id, Promotion.restaurant_subdomain == subdomain)) is None:
        raise HTTPException(status_code=404, detail="Promotion not found.")
    try:
        promotion = set_promotion_active(db, principal=PromotionAdminPrincipal(user_id=auth.user.id, permissions=frozenset({"promotion:manage"})), promotion_id=promotion_id, is_active=is_active, commit=True)
    except PromotionError as exc:
        db.rollback(); raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc
    return {"id": promotion.id, "is_active": promotion.is_active}


@router.get("/restaurants/{subdomain}/analytics")
def analytics(subdomain: str, auth: AuthenticatedSession = Depends(get_current_session), db: Session = Depends(get_db), days: int = Query(default=30, ge=1, le=366)):
    try: require_access(db, user_id=auth.user.id, subdomain=subdomain, permission="analytics")
    except PermissionError as exc: _forbidden(exc)
    totals = db.execute(text("""SELECT COUNT(*) AS total_orders, COALESCE(SUM(final_total),0) AS gross_sales, COALESCE(AVG(final_total),0) AS average_order_value, COUNT(*) FILTER (WHERE status='delivered') AS completed_orders, COUNT(*) FILTER (WHERE status='cancelled') AS cancelled_orders, COUNT(*) FILTER (WHERE status='rejected') AS rejected_orders FROM menu_backend.orders WHERE subdomain=:s AND created_at >= now() - (:days || ' days')::interval"""), {"s":subdomain,"days":days}).mappings().one()
    trend = db.execute(text("SELECT created_at::date AS date, COUNT(*) AS orders, COALESCE(SUM(final_total),0) AS sales FROM menu_backend.orders WHERE subdomain=:s AND created_at >= now() - (:days || ' days')::interval GROUP BY created_at::date ORDER BY date"), {"s":subdomain,"days":days}).mappings().all()
    return {"days": days, "summary": dict(totals), "trend": [dict(x) for x in trend]}
