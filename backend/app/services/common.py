"""Helpers shared by the services."""

from dataclasses import asdict
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.errors import CommerceError
from app.guardrails import dish_problems, qty_problem, restaurant_problem
from app.models import Confirmation, Dish, Profile, Restaurant, User


def lock_user(session: Session, user: User) -> None:
    """Row lock on the user. Every cart or order change takes it first, so one user's
    changes run one at a time and always lock in the same order (no deadlocks)."""
    session.execute(select(User.id).where(User.id == user.id).with_for_update())


def load_profile(session: Session, user: User) -> Profile:
    return session.scalars(select(Profile).where(Profile.user_id == user.id)).one()


def ensure_dish_allowed(dish: Dish, profile: Profile) -> None:
    problems = dish_problems(dish, profile.diet, profile.allergens)
    if problems:
        raise CommerceError(
            422,
            problems[0].code,
            f"Dish {dish.id} is not allowed for this user: " + "; ".join(p.message for p in problems),
            dish_id=dish.id,
            reasons=[asdict(p) for p in problems],
        )


def ensure_open(restaurant: Restaurant) -> None:
    problem = restaurant_problem(restaurant.is_open)
    if problem:
        raise CommerceError(409, problem.code, f"{problem.message} ({restaurant.id})", restaurant_id=restaurant.id)


def ensure_qty(qty: int) -> None:
    problem = qty_problem(qty)
    if problem:
        raise CommerceError(422, problem.code, problem.message)


def void_open_confirmations(session: Session, user: User, now: datetime) -> None:
    session.flush()
    session.execute(
        update(Confirmation)
        .where(Confirmation.user_id == user.id, Confirmation.used_at.is_(None), Confirmation.voided_at.is_(None))
        .values(voided_at=now)
    )
