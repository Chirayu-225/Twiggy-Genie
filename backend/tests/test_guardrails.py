"""Unit tests for the pure rule functions. No database."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.eta import haversine_km, listing_eta, order_eta, travel_minutes
from app.guardrails import (
    budget_warning,
    extra_confirmation_reasons,
    dish_problems,
    qty_problem,
    restaurant_problem,
)
from app.services.cart import cart_hash
from app.services.orders import simulated_status


def dish(veg_type="veg", jain=False, allergens=()):
    return SimpleNamespace(veg_type=veg_type, jain_friendly=jain, allergens=list(allergens))


@pytest.mark.parametrize("diet,veg_type,jain,allowed", [
    ("veg", "veg", False, True), ("veg", "egg", False, False), ("veg", "nonveg", False, False),
    ("eggetarian", "veg", False, True), ("eggetarian", "egg", False, True), ("eggetarian", "nonveg", False, False),
    ("nonveg", "veg", False, True), ("nonveg", "egg", False, True), ("nonveg", "nonveg", False, True),
    ("jain", "veg", True, True), ("jain", "veg", False, False), ("jain", "egg", True, False),
    ("unknown", "veg", True, False),
])
def test_diet_rules(diet, veg_type, jain, allowed):
    problems = dish_problems(dish(veg_type, jain), diet, [])
    assert (problems == []) is allowed
    if not allowed:
        assert problems[0].code == "DIET_CONFLICT"


def test_allergen_overlap():
    assert dish_problems(dish(allergens=["gluten", "soy"]), "nonveg", ["soy"])[0].code == "ALLERGEN_CONFLICT"
    assert dish_problems(dish(allergens=["gluten"]), "nonveg", ["soy"]) == []
    both = dish_problems(dish("nonveg", allergens=["egg"]), "veg", ["egg"])
    assert [p.code for p in both] == ["ALLERGEN_CONFLICT", "DIET_CONFLICT"]


def test_closed_restaurant():
    assert restaurant_problem(False).code == "RESTAURANT_CLOSED"
    assert restaurant_problem(True) is None


@pytest.mark.parametrize("qty,ok", [(1, True), (20, True), (0, False), (21, False), (True, False), (2.0, False)])
def test_qty(qty, ok):
    assert (qty_problem(qty) is None) is ok


def test_money_rules():
    assert budget_warning(500, 500) is None and budget_warning(501, 500)


@pytest.mark.parametrize("total, budget, reasons", [
    (500, 500, 0), (501, 500, 1), (2000, 2000, 0), (2001, 5000, 1), (2001, 2000, 2), (1500, 5000, 0), (100, 99, 1),
])
def test_a_second_yes_is_needed_above_the_budget_or_2000(total, budget, reasons):
    assert len(extra_confirmation_reasons(total, budget)) == reasons


def test_cart_hash_ignores_order_but_not_content():
    a = cart_hash("R001", [("D0001", 2), ("D0005", 1)])
    assert a == cart_hash("R001", [("D0005", 1), ("D0001", 2)])
    assert a != cart_hash("R001", [("D0001", 3), ("D0005", 1)])
    assert a != cart_hash("R002", [("D0001", 2), ("D0005", 1)])


def test_eta_math():
    assert haversine_km(12.9, 77.6, 12.9, 77.6) == 0
    assert haversine_km(0, 0, 1, 0) == pytest.approx(111.19, abs=0.01)
    assert travel_minutes(10) == 30
    assert listing_eta(12.5, 1) == 13 + 3
    assert order_eta(10, 2.1) == 16


def test_simulated_status():
    t0 = datetime(2026, 12, 22, tzinfo=timezone.utc)
    at = lambda s: t0 + timedelta(seconds=s)  # noqa: E731
    assert [simulated_status("PLACED", t0, at(s), 20) for s in (0, 19, 20, 40, 60, 80, 9999)] == [
        "PLACED", "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "DELIVERED",
    ]
    assert simulated_status("PLACED", t0, t0, 0) == "DELIVERED"
    assert simulated_status("CANCELLED", t0, at(9999), 20) == "CANCELLED"
    assert simulated_status("PREPARING", t0, at(0), 20) == "PREPARING"  # never backwards
