"""Group orders. The host uses the normal login. Friends send the token of the share link in a header,
so it does not appear in server logs. Logic lives in app.services.groups."""

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.clock import Clock, get_clock
from app.db import get_session
from app.models import User
from app.schemas import Allergen
from app.services import groups as service

router = APIRouter(tags=["group orders"])


class FriendItemBody(BaseModel):
    dish_id: str = Field(min_length=1, max_length=20)
    qty: int = Field(default=1, ge=1, le=20, strict=True)
    name: str = Field(min_length=1, max_length=60)
    allergens: list[Allergen] = Field(default=[], max_length=7)


def group_token(x_group_token: str = Header(min_length=1, max_length=100)) -> str:
    return x_group_token


@router.post("/group-order", status_code=201)
def create_link(
    user: User = Depends(get_current_user), session: Session = Depends(get_session), clock: Clock = Depends(get_clock)
) -> service.ShareLink:
    return service.create_link(session, user, clock())


@router.get("/group-order")
def link_status(
    user: User = Depends(get_current_user), session: Session = Depends(get_session), clock: Clock = Depends(get_clock)
) -> service.GroupStatus:
    return service.link_status(session, user, clock())


@router.delete("/group-order")
def close_link(
    user: User = Depends(get_current_user), session: Session = Depends(get_session), clock: Clock = Depends(get_clock)
) -> service.GroupStatus:
    return service.close_link(session, user, clock())


@router.get("/group")
def view(
    token: str = Depends(group_token), session: Session = Depends(get_session), clock: Clock = Depends(get_clock)
) -> service.GroupView:
    return service.view(session, token, clock())


@router.post("/group/items")
def add_item(
    body: FriendItemBody,
    token: str = Depends(group_token),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.GroupView:
    return service.friend_add(session, token, body.dish_id, body.qty, body.name, list(body.allergens), clock())
