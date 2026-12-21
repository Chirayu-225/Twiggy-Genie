"""Profile rules shared by the profile route and the eval token route."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
Allergen = Literal["dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"]
MAX_BUDGET = 1_000_000  # stops numbers too large for the database column


class Preferences(BaseModel):
    diet: Diet
    allergens: list[Allergen]

    @field_validator("allergens")
    @classmethod
    def no_duplicates(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


def budget_field():
    return Field(gt=0, le=MAX_BUDGET, strict=True)
