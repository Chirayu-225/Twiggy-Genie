"""Restaurant search and menus. Logic lives in app.services.restaurants."""

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.db import get_session
from app.models import User
from app.schemas import Allergen
from app.services import restaurants as service

router = APIRouter(tags=["restaurants"])


@router.get("/restaurants")
def search_restaurants(
    city: str | None = Query(None, max_length=100),
    cuisine: str | None = Query(None, max_length=100),
    veg: bool | None = None,
    min_rating: float | None = Query(None, ge=0, le=5),
    max_price_band: int | None = Query(None, ge=1, le=4),
    max_eta: int | None = Query(None, ge=1),
    open_only: bool = False,
    max_price: int | None = Query(None, ge=1),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> service.SearchOut:
    return service.search_restaurants(
        session, user, city=city, cuisine=cuisine, veg=veg, min_rating=min_rating,
        max_price_band=max_price_band, max_eta=max_eta, open_only=open_only, max_price=max_price,
    )


@router.get("/restaurants/{restaurant_id}/menu")
def get_menu(
    restaurant_id: str,
    veg_type: Literal["veg", "egg", "nonveg"] | None = None,
    max_price: int | None = Query(None, ge=1),
    exclude_allergens: list[Allergen] = Query(default=[]),
    jain_only: bool = False,
    max_spice: int | None = Query(None, ge=0, le=5),
    max_eta: int | None = Query(None, ge=1),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> service.MenuOut:
    return service.get_menu(
        session, user, restaurant_id, veg_type=veg_type, max_price=max_price,
        exclude_allergens=exclude_allergens, jain_only=jain_only, max_spice=max_spice, max_eta=max_eta,
    )
