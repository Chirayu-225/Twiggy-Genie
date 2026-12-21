"""Orders. Logic lives in app.services.orders."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.clock import Clock, get_clock
from app.db import get_session
from app.models import User
from app.services import orders as service

router = APIRouter(prefix="/orders", tags=["orders"])


class PlaceBody(BaseModel):
    confirmation_id: str = Field(min_length=1, max_length=100)
    extra_confirm: bool = Field(default=False, strict=True)  # only a real JSON true counts


@router.post("/preview")
def preview_order(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.PreviewOut:
    return service.preview_order(session, user, clock())


@router.post("", status_code=201)
def place_order(
    body: PlaceBody,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.OrderOut:
    return service.place_order(session, user, body.confirmation_id, body.extra_confirm, clock())


@router.get("")
def list_orders(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> list[service.OrderOut]:
    return service.list_orders(session, user, clock())


@router.get("/{order_id}")
def get_order(
    order_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.OrderOut:
    return service.get_order(session, user, order_id, clock())


@router.post("/{order_id}/cancel")
def cancel_order(
    order_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.OrderOut:
    return service.cancel_order(session, user, order_id, clock())
