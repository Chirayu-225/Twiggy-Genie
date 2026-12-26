"""Order preview, placement, tracking and cancellation.

Confirmation ids: preview_order makes one. It is random, single use, bound to the user and
to the cart hash, and valid for 10 minutes. place_order checks it inside one transaction
under row locks, re-runs every guardrail, and only then creates the order.

The delivery address comes only from the profile. The preview stores it on the confirmation, and the order
copies it from there, so the order uses the address that the user saw. No request can send an address.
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
from app.guardrails import EXTRA_CONFIRMATION_THRESHOLD, budget_warning, extra_confirmation_reasons
from app.models import Cart, Confirmation, Dish, Order, OrderItem, Profile, Restaurant, User
from app.services.cart import AddedBy, Line, additions, cart_hash, cart_lines, get_cart, to_lines
from app.services.common import (
    ensure_dish_allowed,
    ensure_open,
    ensure_qty,
    load_profile,
    lock_user,
    void_open_confirmations,
)
from app.services.groups import close_groups

CONFIRMATION_TTL = timedelta(minutes=10)
FLOW = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
CANCELLABLE = ("PLACED", "ACCEPTED")
NO_ADDRESS = "No delivery address is saved. Please add it in Profile."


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
    delivery_address: str | None  # from the profile
    warnings: list[str]  # city, time limit, extra-confirmation and address notes, ready to show to the user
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
    delivery_address: str | None


@dataclass
class CheckedCart:
    restaurant: Restaurant
    profile: Profile
    lines: list[tuple[Dish, int]]
    added: dict[str, list[AddedBy]]  # group order: who added what
    total: int
    hash: str
    eta_minutes: int
    km: float  # from the centre of the user's city to the restaurant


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
        added=additions(session, cart),
        total=sum(dish.price * qty for dish, qty in lines),
        hash=cart_hash(restaurant.id, [(dish.id, qty) for dish, qty in lines]),
        eta_minutes=order_eta(max(dish.prep_minutes for dish, _ in lines), km),
        km=km,
    )


def _duration(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest} min" if hours else f"{rest} min"


def _city_warnings(restaurant: Restaurant, user: User, eta_minutes: int) -> list[str]:
    """A warning only: an order from another city stays allowed, so test users can use the fixed dish ids."""
    if restaurant.city == user.city:
        return []
    return [
        f"Different city: {restaurant.name} is in {restaurant.city}, but your city is {user.city}. "
        f"Delivery takes about {_duration(eta_minutes)}. Check this before you say yes."
    ]


def _time_warnings(checked: CheckedCart, max_eta: int | None) -> list[str]:
    """A warning only, when the order takes longer than the limit of the caller. It names the slow dishes."""
    if max_eta is None or checked.eta_minutes <= max_eta:
        return []
    times = [(dish.name, order_eta(dish.prep_minutes, checked.km)) for dish, _ in checked.lines]
    slow = ", ".join(f"{name} ({_duration(minutes)})" for name, minutes in times if minutes > max_eta)
    return [
        f"Over your time limit: you asked for delivery within {_duration(max_eta)}, but this order takes about "
        f"{_duration(checked.eta_minutes)}. Too slow: {slow}. Check this before you say yes."
    ]


def preview_order(session: Session, user: User, now: datetime, max_eta: int | None = None) -> PreviewOut:
    """Summary of the cart and a new confirmation id. Older open ids of this user are voided.
    max_eta only adds a warning; it is not stored and place_order does not see it."""
    lock_user(session, user)
    checked = _checked_cart(session, user)
    void_open_confirmations(session, user, now)
    address = (checked.profile.address or "").strip() or None
    confirmation = Confirmation(
        id=secrets.token_urlsafe(24),
        user_id=user.id,
        cart_hash=checked.hash,
        total=checked.total,
        expires_at=now + CONFIRMATION_TTL,
        delivery_address=address,
    )
    session.add(confirmation)
    session.commit()
    budget = checked.profile.default_budget
    reasons = extra_confirmation_reasons(checked.total, budget)
    return PreviewOut(
        confirmation_id=confirmation.id,
        expires_at=confirmation.expires_at,
        restaurant_id=checked.restaurant.id,
        restaurant_name=checked.restaurant.name,
        items=to_lines(checked.lines, checked.added),
        total=checked.total,
        eta_minutes=checked.eta_minutes,
        budget=budget,
        budget_warning=budget_warning(checked.total, budget),
        requires_extra_confirmation=bool(reasons),
        delivery_address=address,
        # A missing address does not block the order: the test users of the eval token route have none.
        warnings=_city_warnings(checked.restaurant, user, checked.eta_minutes)  # first: the user must see it
        + _time_warnings(checked, max_eta)
        + [f"{reason}. A second yes is needed before the order." for reason in reasons]
        + ([] if address else [NO_ADDRESS]),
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
    # The budget of now counts, not the one at the preview.
    reasons = extra_confirmation_reasons(checked.total, checked.profile.default_budget)
    if reasons and extra_confirm is not True:
        raise CommerceError(
            409,
            "EXTRA_CONFIRMATION_REQUIRED",
            f"{'. '.join(reasons)}. Ask the user again, then send extra_confirm true.",
            total=checked.total,
            budget=checked.profile.default_budget,
        )
    order = Order(
        user_id=user.id,
        restaurant_id=checked.restaurant.id,
        total=checked.total,
        status="PLACED",
        placed_at=now,
        eta_minutes=checked.eta_minutes,
        delivery_address=confirmation.delivery_address,
    )
    session.add(order)
    session.flush()
    session.add_all(
        OrderItem(order_id=order.id, dish_id=dish.id, name=dish.name, price=dish.price, qty=qty,
                  added_by=[a.model_dump() for a in checked.added.get(dish.id, [])] or None)
        for dish, qty in checked.lines
    )
    confirmation.used_at = now
    void_open_confirmations(session, user, now)
    session.execute(delete(Cart).where(Cart.user_id == user.id))
    close_groups(session, user, now)  # friends must not add to the next cart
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
        items=[Line(dish_id=i.dish_id, name=i.name, price=i.price, qty=i.qty, line_total=i.price * i.qty,
                    added_by=i.added_by or []) for i in items],
        can_cancel=order.status in CANCELLABLE,
        delivery_address=order.delivery_address,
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
