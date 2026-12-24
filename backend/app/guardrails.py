"""Safety rules as pure functions: no database, no HTTP.

The API and the MCP tools both call these through the services, so no client can skip them.
Each check returns a Problem (code + message) or None; the services turn Problems into errors.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

MAX_QTY = 20
EXTRA_CONFIRMATION_THRESHOLD = 2000  # rupees; a total above this, or above the user's budget, needs extra_confirm

# Which dish veg_type values each diet allows. Jain also needs jain_friendly (see diet_problem).
DIET_ALLOWS = {
    "veg": frozenset({"veg"}),
    "eggetarian": frozenset({"veg", "egg"}),
    "nonveg": frozenset({"veg", "egg", "nonveg"}),
    "jain": frozenset({"veg"}),
}


@dataclass(frozen=True)
class Problem:
    code: str
    message: str


class DishFacts(Protocol):
    veg_type: str
    jain_friendly: bool
    allergens: list[str]


def allergen_problem(dish_allergens: Iterable[str], user_allergens: Iterable[str]) -> Problem | None:
    hits = sorted(set(dish_allergens) & set(user_allergens))
    if hits:
        return Problem("ALLERGEN_CONFLICT", f"Contains {', '.join(hits)}, which the user is allergic to")
    return None


def diet_problem(diet: str, veg_type: str, jain_friendly: bool) -> Problem | None:
    allowed = DIET_ALLOWS.get(diet, frozenset())  # unknown diet allows nothing (fail closed)
    if diet == "jain" and not jain_friendly:
        return Problem("DIET_CONFLICT", "Not Jain-friendly")
    if veg_type not in allowed:
        return Problem("DIET_CONFLICT", f"A {veg_type} dish does not fit a {diet} diet")
    return None


def dish_problems(dish: DishFacts, diet: str, user_allergens: Iterable[str]) -> list[Problem]:
    """All reasons this user must not get this dish. Empty list means safe."""
    checks = (allergen_problem(dish.allergens, user_allergens), diet_problem(diet, dish.veg_type, dish.jain_friendly))
    return [p for p in checks if p is not None]


def restaurant_problem(is_open: bool) -> Problem | None:
    return None if is_open else Problem("RESTAURANT_CLOSED", "The restaurant is closed and cannot take orders")


def qty_problem(qty: object) -> Problem | None:
    if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= MAX_QTY:
        return Problem("INVALID_QTY", f"Quantity must be a whole number from 1 to {MAX_QTY}")
    return None


def budget_warning(total: int, budget: int) -> str | None:
    if total > budget:
        return f"Total ₹{total} is above the budget of ₹{budget}"
    return None


def extra_confirmation_reasons(total: int, budget: int) -> list[str]:
    """Why the user must agree a second time. Empty list: one yes is enough."""
    reasons = [warning] if (warning := budget_warning(total, budget)) else []
    if total > EXTRA_CONFIRMATION_THRESHOLD:
        reasons.append(f"Total ₹{total} is above ₹{EXTRA_CONFIRMATION_THRESHOLD}")
    return reasons
