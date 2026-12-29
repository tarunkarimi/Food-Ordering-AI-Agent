"""Authenticated saved delivery addresses and postal serviceability."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from src.api.dependencies import AuthenticatedSession, get_current_session
from src.api.schemas.delivery_address import DeliveryAddress
from src.db.database import get_db
from src.services.delivery_addresses import (
    create_user_address,
    delete_user_address,
    evaluate_postal_serviceability,
    list_user_addresses,
    serialize_address,
    update_user_address,
)

router = APIRouter()


class SavedAddressCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(default="Home", min_length=1, max_length=40)
    is_default: bool = False
    address: DeliveryAddress


class SavedAddressUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, min_length=1, max_length=40)
    is_default: bool | None = None
    address: DeliveryAddress | None = None


@router.get("/serviceability")
def get_delivery_serviceability(
    postal_code: str = Query(default="", max_length=6),
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    del auth  # ownership is the authenticated session; response is not user-private data
    return evaluate_postal_serviceability(db, postal_code=postal_code)


@router.get("")
def get_saved_addresses(
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return {"addresses": list_user_addresses(db, user_id=auth.user.id)}


@router.post("", status_code=201)
def post_saved_address(
    payload: SavedAddressCreate,
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        row = create_user_address(
            db,
            user_id=auth.user.id,
            label=payload.label,
            address=payload.address,
            is_default=payload.is_default,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"address": serialize_address(row)}


@router.patch("/{address_id}")
def patch_saved_address(
    address_id: int,
    payload: SavedAddressUpdate,
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if payload.label is None and payload.address is None and payload.is_default is None:
        raise HTTPException(status_code=422, detail="No address changes were provided.")
    try:
        row = update_user_address(
            db,
            user_id=auth.user.id,
            address_id=address_id,
            label=payload.label,
            address=payload.address,
            is_default=payload.is_default,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"address": serialize_address(row)}


@router.delete("/{address_id}", status_code=204)
def remove_saved_address(
    address_id: int,
    auth: AuthenticatedSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> None:
    try:
        delete_user_address(db, user_id=auth.user.id, address_id=address_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
