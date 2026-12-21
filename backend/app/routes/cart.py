"""The cart. Logic lives in app.services.cart."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.clock import Clock, get_clock
from app.db import get_session
from app.models import User
from app.services import cart as service

router = APIRouter(prefix="/cart", tags=["cart"])


class AddItemBody(BaseModel):
    dish_id: str = Field(min_length=1, max_length=20)
    qty: int = Field(default=1, ge=1, le=20, strict=True)


class QtyBody(BaseModel):
    qty: int = Field(ge=1, le=20, strict=True)


@router.get("")
def view_cart(user: User = Depends(get_current_user), session: Session = Depends(get_session)) -> service.CartOut:
    return service.view_cart(session, user)


@router.post("/items")
def add_item(
    body: AddItemBody,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.CartOut:
    return service.add_item(session, user, body.dish_id, body.qty, clock())


@router.patch("/items/{dish_id}")
def set_item_qty(
    dish_id: str,
    body: QtyBody,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.CartOut:
    return service.set_item_qty(session, user, dish_id, body.qty, clock())


@router.delete("/items/{dish_id}")
def remove_item(
    dish_id: str,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.CartOut:
    return service.remove_item(session, user, dish_id, clock())


@router.delete("")
def clear_cart(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.CartOut:
    return service.clear_cart(session, user, clock())
