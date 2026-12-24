"""Group orders: friends add dishes to the host's cart with a share link, without an account.

A friend can only read this cart and add to it. The link is no login: it opens no other route, so only
the host can change or remove dishes, preview and place the order. Every dish passes the same checks as
the host's own add_to_cart, plus the allergens that the friend states. Any addition voids the host's
open confirmation ids, as every cart change does.
"""

import re
import secrets
from datetime import datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from app.errors import CommerceError
from app.guardrails import allergen_problem, dish_problems, restaurant_problem
from app.models import CartAddition, Dish, GroupOrder, Restaurant, User
from app.sanitizer import contains_instructions
from app.security import hash_token
from app.services import cart as cart_service
from app.services.common import load_profile, lock_user

LINK_LIFETIME = timedelta(hours=2)
MAX_FRIEND_ITEMS = 30  # quantity that friends can have in the cart through one link
REQUESTS_PER_MINUTE = 120  # per link, all friends together. The page asks for the cart every 10 seconds
_NAME = re.compile(r"[^\W_][\w .\-\u0900-\u097F]{0,23}")  # letters, digits, spaces, dots, hyphens


class ShareLink(BaseModel):
    token: str  # shown once; only its hash is stored
    expires_at: datetime


class GroupStatus(BaseModel):
    open: bool
    expires_at: datetime | None


class FriendDish(BaseModel):
    id: str
    name: str
    price: int
    veg_type: str
    spice_level: int
    allergens: list[str]


class GroupView(BaseModel):
    """What a friend may see: the cart and the dishes that can be added. Nothing about the host."""

    restaurant_name: str | None
    expires_at: datetime
    items: list[cart_service.Line]
    total: int
    dishes: list[FriendDish]


def _open_groups(user: User, now: datetime):
    return GroupOrder.user_id == user.id, GroupOrder.closed_at.is_(None), GroupOrder.expires_at > now


def close_groups(session: Session, user: User, now: datetime) -> None:
    """The caller commits."""
    session.execute(update(GroupOrder).where(GroupOrder.user_id == user.id, GroupOrder.closed_at.is_(None)).values(closed_at=now))


# ---------- host ----------

def create_link(session: Session, user: User, now: datetime) -> ShareLink:
    """A new link. An older link of this host stops working."""
    lock_user(session, user)
    if cart_service.get_cart(session, user) is None:
        raise CommerceError(409, "CART_EMPTY", "Add a dish first. Friends can add dishes only from the restaurant of your cart.")
    close_groups(session, user, now)
    token = secrets.token_urlsafe(24)
    group = GroupOrder(user_id=user.id, token_hash=hash_token(token), expires_at=now + LINK_LIFETIME, window_start=now)
    session.add(group)
    session.commit()
    return ShareLink(token=token, expires_at=group.expires_at)


def link_status(session: Session, user: User, now: datetime) -> GroupStatus:
    expires_at = session.scalar(select(GroupOrder.expires_at).where(*_open_groups(user, now)))
    return GroupStatus(open=expires_at is not None, expires_at=expires_at)


def close_link(session: Session, user: User, now: datetime) -> GroupStatus:
    lock_user(session, user)
    close_groups(session, user, now)
    session.commit()
    return GroupStatus(open=False, expires_at=None)


# ---------- friends ----------

def _enter(session: Session, token: str, now: datetime) -> tuple[GroupOrder, User]:
    """The open group of a token, and its host. Counts the request in the same statement."""
    new_window = GroupOrder.window_start <= now - timedelta(minutes=1)
    group = session.scalar(
        update(GroupOrder)
        .where(GroupOrder.token_hash == hash_token(token), GroupOrder.closed_at.is_(None), GroupOrder.expires_at > now)
        .values(window_requests=case((new_window, 1), else_=GroupOrder.window_requests + 1),
                window_start=case((new_window, now), else_=GroupOrder.window_start))
        .returning(GroupOrder)
    )
    session.commit()
    if group is None:  # unknown, expired and closed look the same
        raise CommerceError(404, "GROUP_LINK_INVALID", "This link is not valid any more. Ask your friend for a new one.")
    if group.window_requests > REQUESTS_PER_MINUTE:
        raise CommerceError(429, "GROUP_RATE_LIMIT", "Too many requests with this link. Wait a minute.")
    return group, session.get(User, group.user_id)


def clean_name(name: str) -> str:
    """A short plain name. The host's agent reads it, so it must not hold a sentence for an AI."""
    name = " ".join(name.split())
    if not _NAME.fullmatch(name) or contains_instructions(name):
        raise CommerceError(422, "INVALID_NAME", "Use a short name: at most 24 letters, digits or spaces.")
    return name


def _view(session: Session, group: GroupOrder, host: User) -> GroupView:
    cart = cart_service.view_cart(session, host)
    dishes = []
    if cart.restaurant_id and not restaurant_problem(session.get(Restaurant, cart.restaurant_id).is_open):
        profile = load_profile(session, host)
        for dish in session.scalars(select(Dish).where(Dish.restaurant_id == cart.restaurant_id).order_by(Dish.name, Dish.id)):
            if not dish_problems(dish, profile.diet, profile.allergens):
                dishes.append(FriendDish(id=dish.id, name=dish.name, price=dish.price, veg_type=dish.veg_type,
                                         spice_level=dish.spice_level, allergens=dish.allergens))
    return GroupView(restaurant_name=cart.restaurant_name, expires_at=group.expires_at, items=cart.items,
                     total=cart.total, dishes=dishes)


def view(session: Session, token: str, now: datetime) -> GroupView:
    return _view(session, *_enter(session, token, now))


def friend_add(session: Session, token: str, dish_id: str, qty: int, name: str, allergens: list[str], now: datetime) -> GroupView:
    group, host = _enter(session, token, now)
    name = clean_name(name)
    lock_user(session, host)  # from here on the host cannot order, close the link or change the cart
    if session.scalar(select(GroupOrder.id).where(GroupOrder.id == group.id, GroupOrder.closed_at.is_(None))) is None:
        raise CommerceError(404, "GROUP_LINK_INVALID", "This link is not valid any more. Ask your friend for a new one.")
    cart = cart_service.get_cart(session, host)
    if cart is None:
        raise CommerceError(409, "GROUP_CART_EMPTY", "The cart is empty now. Your friend must add the first dish.")
    dish = session.get(Dish, dish_id)
    if dish is None or dish.restaurant_id != cart.restaurant_id:
        raise CommerceError(422, "WRONG_RESTAURANT", "Only dishes from the restaurant of this cart can be added.")
    if allergen_problem(dish.allergens, allergens):
        raise CommerceError(422, "FRIEND_ALLERGEN", f"Not added. {dish.name} contains "
                            f"{', '.join(sorted(set(dish.allergens) & set(allergens)))}, and you said that you are allergic to it.")
    profile = load_profile(session, host)
    if dish_problems(dish, profile.diet, profile.allergens):
        # No reason: the diet and the allergies of the host are private. add_item below checks again.
        raise CommerceError(422, "NOT_ALLOWED_FOR_HOST", "This dish does not fit the food rules of this order.")
    added = session.scalar(select(func.coalesce(func.sum(CartAddition.qty), 0)).where(CartAddition.group_id == group.id))
    if added + qty > MAX_FRIEND_ITEMS:
        raise CommerceError(422, "GROUP_ITEM_LIMIT", f"Friends can add at most {MAX_FRIEND_ITEMS} items with one link.")
    cart_service.add_item(session, host, dish_id, qty, now, friend=(group.id, name))
    return _view(session, group, host)
