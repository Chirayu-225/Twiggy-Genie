"""Checks on the seeded database. These tests only read."""

import pytest
from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import Dish, Restaurant


@pytest.fixture(scope="module")
def session():
    with SessionLocal() as s:
        yield s


def count(session, model, *where) -> int:
    return session.scalar(select(func.count()).select_from(model).where(*where))


def test_restaurant_count(session):
    assert count(session, Restaurant) == 120


def test_dish_count(session):
    assert count(session, Dish) == 3000


def test_closed_restaurant_count(session):
    assert count(session, Restaurant, Restaurant.is_open.is_(False)) == 9


def test_every_dish_has_a_restaurant(session):
    query = (
        select(func.count())
        .select_from(Dish)
        .outerjoin(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.id.is_(None))
    )
    assert session.scalar(query) == 0


def test_original_ids_are_kept(session):
    restaurant_ids = set(session.scalars(select(Restaurant.id)))
    dish_ids = set(session.scalars(select(Dish.id)))
    assert restaurant_ids == {f"R{n:03d}" for n in range(1, 121)}
    assert dish_ids == {f"D{n:04d}" for n in range(1, 3001)}
