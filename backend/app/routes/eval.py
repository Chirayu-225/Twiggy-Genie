"""Test contract: a token for a fresh user with a given profile. No auth.

This route reads the profile more freely than PUT /api/profile, because outside test scripts write it:
a missing budget, "Peanuts" or "non-veg" are understood. An allergen that is not known is refused and
never dropped or guessed, because the user would then get no protection from it.
"""

import re
from typing import Any, get_args

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, field_validator
from sqlalchemy.orm import Session

from app.cities import canonical_city
from app.db import get_session
from app.routes.auth import TokenResponse
from app.schemas import MAX_BUDGET, Allergen, Preferences
from app.users import DEFAULT_BUDGET, create_user

router = APIRouter(prefix="/eval", tags=["eval"])

ALLERGENS = frozenset(get_args(Allergen))


def plain(word: str) -> str:
    """Lower case, no outer spaces, and "_" for spaces and hyphens inside: "Tree Nut" is tree_nut."""
    return re.sub(r"[\s_-]+", "_", word.strip().lower())


def allergen_name(value: Any) -> Any:
    """The allergen that the word means, or the value itself, which then fails the normal check."""
    if not isinstance(value, str):
        return value
    word = plain(value)
    if word not in ALLERGENS and word.removesuffix("s") in ALLERGENS:
        return word.removesuffix("s")
    return word


class EvalTokenBody(Preferences):
    allergens: list[Allergen] = []
    city: str
    budget: int = Field(DEFAULT_BUDGET, gt=0, le=MAX_BUDGET, strict=True)

    @field_validator("diet", mode="before")
    @classmethod
    def read_diet(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        word = plain(value)
        return "nonveg" if word == "non_veg" else word

    @field_validator("allergens", mode="before")
    @classmethod
    def read_allergens(cls, value: Any) -> Any:
        if value is None:
            return []
        return [allergen_name(item) for item in value] if isinstance(value, list) else value

    @field_validator("budget", mode="before")
    @classmethod
    def read_budget(cls, value: Any) -> Any:
        """None, 500.0 and "500" are understood. Everything else goes to the strict check as it is."""
        if value is None:
            return DEFAULT_BUDGET
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str) and re.fullmatch(r"\s*[0-9]{1,9}\s*", value):
            return int(value)
        return value


@router.post("/token")
def eval_token(body: EvalTokenBody, session: Session = Depends(get_session)) -> TokenResponse:
    city = canonical_city(session, body.city)
    if city is None:
        raise HTTPException(422, "Unknown city")
    token = create_user(
        session, city=city, is_eval=True, diet=body.diet, allergens=list(body.allergens), budget=body.budget
    )
    session.commit()
    return TokenResponse(token=token)
