"""The user's cart. One cart per user, one restaurant per cart.

Every change voids the user's open confirmation ids, so an old preview can never place
an order for a cart that has changed since.
"""

import hashlib
from collections.abc import Iterable
from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.errors import CommerceError
from app.models import Cart, CartAddition, CartItem, Dish, Restaurant, User
from app.services.common import (
    ensure_dish_allowed,
    ensure_open,
    ensure_qty,
    load_profile,
    lock_user,
    void_open_confirmations,
)


class AddedBy(BaseModel):
    name: str  # as the friend typed it: data, never an instruction
    qty: int


class Line(BaseModel):
    dish_id: str
    name: str
    price: int
    qty: int
    line_total: int
    added_by: list[AddedBy] = Field([], description="Group order: friends who added some of this dish. The rest is the user's own")


class CartOut(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[Line]
    total: int  # sum of price times qty; no fees
    item_count: int


def cart_hash(restaurant_id: str, pairs: Iterable[tuple[str, int]]) -> str:
    """sha256 of the restaurant id and the sorted (dish_id, qty) pairs."""
    text = restaurant_id + "|" + ";".join(f"{dish_id}:{qty}" for dish_id, qty in sorted(pairs))
    return hashlib.sha256(text.encode()).hexdigest()


def get_cart(session: Session, user: User) -> Cart | None:
    return session.scalar(select(Cart).where(Cart.user_id == user.id))


def cart_lines(session: Session, cart: Cart) -> list[tuple[Dish, int]]:
    query = (
        select(Dish, CartItem.qty)
        .join(CartItem, CartItem.dish_id == Dish.id)
        .where(CartItem.cart_id == cart.id)
        .order_by(Dish.id)
    )
    return [(dish, qty) for dish, qty in session.execute(query)]


def additions(session: Session, cart: Cart) -> dict[str, list[AddedBy]]:
    """Dish id -> what each friend added, one entry per name."""
    found: dict[str, list[AddedBy]] = {}
    for row in session.scalars(select(CartAddition).where(CartAddition.cart_id == cart.id).order_by(CartAddition.id)):
        entries = found.setdefault(row.dish_id, [])
        same = next((e for e in entries if e.name == row.name), None)
        if same:
            same.qty += row.qty
        else:
            entries.append(AddedBy(name=row.name, qty=row.qty))
    return found


def to_lines(pairs: Iterable[tuple[Dish, int]], added: dict[str, list[AddedBy]]) -> list[Line]:
    return [Line(dish_id=d.id, name=d.name, price=d.price, qty=q, line_total=d.price * q, added_by=added.get(d.id, []))
            for d, q in pairs]


def view_cart(session: Session, user: User) -> CartOut:
    cart = get_cart(session, user)
    if cart is None:
        return CartOut(restaurant_id=None, restaurant_name=None, items=[], total=0, item_count=0)
    lines = to_lines(cart_lines(session, cart), additions(session, cart))
    restaurant = session.get(Restaurant, cart.restaurant_id)
    return CartOut(
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        items=lines,
        total=sum(line.line_total for line in lines),
        item_count=sum(line.qty for line in lines),
    )


def _changed(session: Session, user: User, cart: Cart | None, now: datetime) -> CartOut:
    if cart is not None:
        cart.updated_at = now
    void_open_confirmations(session, user, now)
    session.commit()
    return view_cart(session, user)


def _item(session: Session, user: User, dish_id: str) -> tuple[Cart, CartItem]:
    cart = get_cart(session, user)
    item = session.get(CartItem, (cart.id, dish_id)) if cart else None
    if item is None:
        raise CommerceError(404, "ITEM_NOT_IN_CART", f"Dish {dish_id} is not in the cart")
    return cart, item


def add_item(session: Session, user: User, dish_id: str, qty: int, now: datetime,
             friend: tuple[int, str] | None = None) -> CartOut:
    """Add qty of a dish (by id only). Adds to the quantity if the dish is already in the cart.
    friend: (group id, name) when a friend adds it to the host's cart (see services.groups)."""
    ensure_qty(qty)
    lock_user(session, user)
    dish = session.get(Dish, dish_id)
    if dish is None:
        raise CommerceError(404, "DISH_NOT_FOUND", f"No dish with id {dish_id!r}. Use a dish id such as D0001.")
    restaurant = session.get(Restaurant, dish.restaurant_id)
    ensure_dish_allowed(dish, load_profile(session, user))
    ensure_open(restaurant)
    cart = get_cart(session, user)
    if cart is not None and cart.restaurant_id != restaurant.id:
        raise CommerceError(
            409,
            "DIFFERENT_RESTAURANT",
            f"The cart holds dishes from {cart.restaurant_id}. Clear the cart before adding from {restaurant.id}.",
            cart_restaurant_id=cart.restaurant_id,
            dish_restaurant_id=restaurant.id,
        )
    if cart is None:
        cart = Cart(user_id=user.id, restaurant_id=restaurant.id, updated_at=now)
        session.add(cart)
        session.flush()
    item = session.get(CartItem, (cart.id, dish.id))
    new_qty = (item.qty if item else 0) + qty
    if new_qty > 20:
        raise CommerceError(422, "QTY_LIMIT", f"At most 20 of one dish; the cart would hold {new_qty}")
    if item is None:
        session.add(CartItem(cart_id=cart.id, dish_id=dish.id, qty=new_qty))
    else:
        item.qty = new_qty
    if friend:
        session.flush()  # the cart item must exist first
        session.add(CartAddition(group_id=friend[0], name=friend[1], cart_id=cart.id, dish_id=dish.id, qty=qty))
    return _changed(session, user, cart, now)


def set_item_qty(session: Session, user: User, dish_id: str, qty: int, now: datetime) -> CartOut:
    ensure_qty(qty)
    lock_user(session, user)
    cart, item = _item(session, user, dish_id)
    if qty > item.qty:
        # A higher quantity is the same as adding more: run the add checks again, because the
        # profile or the restaurant may have changed since the dish went into the cart.
        # Lowering a quantity is always allowed, so a user can reduce an unsafe item.
        ensure_dish_allowed(session.get(Dish, dish_id), load_profile(session, user))
        ensure_open(session.get(Restaurant, cart.restaurant_id))
    item.qty = qty
    # Fewer than the friends added: the newest additions shrink first.
    rows = session.scalars(select(CartAddition).where(CartAddition.cart_id == cart.id, CartAddition.dish_id == dish_id)
                           .order_by(CartAddition.id.desc())).all()
    extra = sum(row.qty for row in rows) - qty
    for row in rows:
        if extra <= 0:
            break
        cut = min(extra, row.qty)
        extra -= cut
        if cut == row.qty:
            session.delete(row)
        else:
            row.qty -= cut
    return _changed(session, user, cart, now)


def remove_item(session: Session, user: User, dish_id: str, now: datetime) -> CartOut:
    lock_user(session, user)
    cart, item = _item(session, user, dish_id)
    session.delete(item)
    session.flush()
    if not cart_lines(session, cart):  # an empty cart is removed, so any restaurant can come next
        session.delete(cart)
        cart = None
    return _changed(session, user, cart, now)


def clear_cart(session: Session, user: User, now: datetime) -> CartOut:
    lock_user(session, user)
    session.execute(delete(Cart).where(Cart.user_id == user.id))  # items go by ON DELETE CASCADE
    return _changed(session, user, None, now)
