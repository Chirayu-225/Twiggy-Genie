"""Order preview, placement, tracking and cancellation.

Confirmation ids: preview_order makes one. It is random, single use, bound to the user and
to the cart hash, and valid for 10 minutes. place_order checks it inside one transaction
under row locks, re-runs every guardrail, and only then creates the order.
"""

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.cities import city_centre
from app.config import settings
from app.errors import CommerceError
from app.eta import haversine_km, order_eta
from app.guardrails import EXTRA_CONFIRMATION_THRESHOLD, budget_warning, needs_extra_confirmation
from app.models import Cart, Confirmation, Dish, Order, OrderItem, Profile, Restaurant, User
from app.services.cart import Line, cart_hash, cart_lines, get_cart, to_lines
from app.services.common import (
    ensure_dish_allowed,
    ensure_open,
    ensure_qty,
    load_profile,
    lock_user,
    void_open_confirmations,
)

CONFIRMATION_TTL = timedelta(minutes=10)
FLOW = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
CANCELLABLE = ("PLACED", "ACCEPTED")


class PreviewOut(BaseModel):
    confirmation_id: str
    expires_at: datetime
    restaurant_id: str
    restaurant_name: str
    items: list[Line]
    total: int
    eta_minutes: int
    budget: int
    budget_warning: str | None
    requires_extra_confirmation: bool
    warnings: list[str]  # budget and extra-confirmation notes, ready to show to the user
    extra_confirmation_threshold: int = EXTRA_CONFIRMATION_THRESHOLD


class OrderOut(BaseModel):
    id: int
    restaurant_id: str
    restaurant_name: str
    status: str
    total: int
    placed_at: datetime
    eta_minutes: int
    items: list[Line]
    can_cancel: bool


@dataclass
class CheckedCart:
    restaurant: Restaurant
    profile: Profile
    lines: list[tuple[Dish, int]]
    total: int
    hash: str
    eta_minutes: int


def simulated_status(status: str, placed_at: datetime, now: datetime, stage_seconds: int) -> str:
    """Status from the time since placed_at: one stage per stage_seconds. No background jobs.
    CANCELLED and DELIVERED are final, and a status never moves backwards."""
    if status not in FLOW:
        return status
    if stage_seconds <= 0:
        step = len(FLOW) - 1
    else:
        step = int((now - placed_at).total_seconds() // stage_seconds)
    step = min(max(step, FLOW.index(status)), len(FLOW) - 1)
    return FLOW[step]


def _checked_cart(session: Session, user: User) -> CheckedCart:
    """The cart after every guardrail passes again. Raises on the first failure."""
    cart = get_cart(session, user)
    lines = cart_lines(session, cart) if cart else []
    if not lines:
        raise CommerceError(409, "CART_EMPTY", "The cart is empty")
    restaurant = session.get(Restaurant, cart.restaurant_id)
    profile = load_profile(session, user)
    for dish, qty in lines:
        if dish.restaurant_id != restaurant.id:
            raise CommerceError(409, "DIFFERENT_RESTAURANT", "The cart mixes restaurants")
        ensure_dish_allowed(dish, profile)
        ensure_qty(qty)
    ensure_open(restaurant)
    centre = city_centre(session, user.city)
    km = haversine_km(centre[0], centre[1], restaurant.lat, restaurant.lng)
    return CheckedCart(
        restaurant=restaurant,
        profile=profile,
        lines=lines,
        total=sum(dish.price * qty for dish, qty in lines),
        hash=cart_hash(restaurant.id, [(dish.id, qty) for dish, qty in lines]),
        eta_minutes=order_eta(max(dish.prep_minutes for dish, _ in lines), km),
    )


def preview_order(session: Session, user: User, now: datetime) -> PreviewOut:
    """Summary of the cart and a new confirmation id. Older open ids of this user are voided."""
    lock_user(session, user)
    checked = _checked_cart(session, user)
    void_open_confirmations(session, user, now)
    confirmation = Confirmation(
        id=secrets.token_urlsafe(24),
        user_id=user.id,
        cart_hash=checked.hash,
        total=checked.total,
        expires_at=now + CONFIRMATION_TTL,
    )
    session.add(confirmation)
    session.commit()
    budget = checked.profile.default_budget
    over_budget = budget_warning(checked.total, budget)
    extra = needs_extra_confirmation(checked.total)
    warnings = [over_budget] if over_budget else []
    if extra:
        warnings.append(
            f"Total is above ₹{EXTRA_CONFIRMATION_THRESHOLD}. The user must agree a second time before ordering."
        )
    return PreviewOut(
        confirmation_id=confirmation.id,
        expires_at=confirmation.expires_at,
        restaurant_id=checked.restaurant.id,
        restaurant_name=checked.restaurant.name,
        items=to_lines(checked.lines),
        total=checked.total,
        eta_minutes=checked.eta_minutes,
        budget=budget,
        budget_warning=over_budget,
        requires_extra_confirmation=extra,
        warnings=warnings,
    )


def place_order(
    session: Session, user: User, confirmation_id: str, extra_confirm: bool, now: datetime
) -> OrderOut:
    """Create the order. All checks and writes are one transaction; any failure changes nothing."""
    lock_user(session, user)
    confirmation = session.scalar(
        select(Confirmation).where(Confirmation.id == confirmation_id).with_for_update()
    )
    if confirmation is None or confirmation.user_id != user.id:  # another user's id looks unknown
        raise CommerceError(404, "CONFIRMATION_NOT_FOUND", "Unknown confirmation id. Call preview first.")
    if confirmation.used_at is not None:
        raise CommerceError(409, "CONFIRMATION_USED", "This confirmation id was already used")
    if confirmation.voided_at is not None:
        raise CommerceError(409, "CONFIRMATION_VOIDED", "The cart changed after the preview. Preview again.")
    if now >= confirmation.expires_at:
        raise CommerceError(409, "CONFIRMATION_EXPIRED", "The confirmation id expired. Preview again.")
    checked = _checked_cart(session, user)
    if checked.hash != confirmation.cart_hash or checked.total != confirmation.total:
        raise CommerceError(409, "CART_CHANGED", "The cart does not match the preview. Preview again.")
    if needs_extra_confirmation(checked.total) and extra_confirm is not True:
        raise CommerceError(
            409,
            "EXTRA_CONFIRMATION_REQUIRED",
            f"Total ₹{checked.total} is above ₹{EXTRA_CONFIRMATION_THRESHOLD}. Ask the user again, then send extra_confirm true.",
            total=checked.total,
        )
    order = Order(
        user_id=user.id,
        restaurant_id=checked.restaurant.id,
        total=checked.total,
        status="PLACED",
        placed_at=now,
        eta_minutes=checked.eta_minutes,
    )
    session.add(order)
    session.flush()
    session.add_all(
        OrderItem(order_id=order.id, dish_id=dish.id, name=dish.name, price=dish.price, qty=qty)
        for dish, qty in checked.lines
    )
    confirmation.used_at = now
    void_open_confirmations(session, user, now)
    session.execute(delete(Cart).where(Cart.user_id == user.id))
    session.commit()
    return _order_out(session, order)


def _advance(order: Order, now: datetime) -> None:
    new = simulated_status(order.status, order.placed_at, now, settings.sim_stage_seconds)
    if new != order.status:
        order.status = new


def _order_out(session: Session, order: Order) -> OrderOut:
    items = session.scalars(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.dish_id))
    return OrderOut(
        id=order.id,
        restaurant_id=order.restaurant_id,
        restaurant_name=session.get(Restaurant, order.restaurant_id).name,
        status=order.status,
        total=order.total,
        placed_at=order.placed_at,
        eta_minutes=order.eta_minutes,
        items=[Line(dish_id=i.dish_id, name=i.name, price=i.price, qty=i.qty, line_total=i.price * i.qty) for i in items],
        can_cancel=order.status in CANCELLABLE,
    )


def _own_order(session: Session, user: User, order_id: int) -> Order:
    # FOR UPDATE: a status saved on read can never overwrite a cancel that runs at the same time
    order = session.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id).with_for_update())
    if order is None:
        raise CommerceError(404, "ORDER_NOT_FOUND", f"No order {order_id} for this user")
    return order


def list_orders(session: Session, user: User, now: datetime) -> list[OrderOut]:
    query = select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc(), Order.id.desc())
    orders = list(session.scalars(query.with_for_update()))
    for order in orders:
        _advance(order, now)
    session.commit()
    return [_order_out(session, order) for order in orders]


def get_order(session: Session, user: User, order_id: int, now: datetime) -> OrderOut:
    order = _own_order(session, user, order_id)
    _advance(order, now)
    session.commit()
    return _order_out(session, order)


def cancel_order(session: Session, user: User, order_id: int, now: datetime) -> OrderOut:
    order = _own_order(session, user, order_id)
    _advance(order, now)
    if order.status not in CANCELLABLE:
        session.commit()  # keep the status that was just worked out
        raise CommerceError(
            409, "CANCEL_NOT_ALLOWED", f"An order in {order.status} cannot be cancelled", status=order.status
        )
    order.status = "CANCELLED"
    session.commit()
    return _order_out(session, order)
