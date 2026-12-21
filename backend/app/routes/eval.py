"""Test contract: a token for a fresh user with a given profile. No auth."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.cities import canonical_city
from app.db import get_session
from app.routes.auth import TokenResponse
from app.schemas import Preferences, budget_field
from app.users import create_user

router = APIRouter(prefix="/eval", tags=["eval"])


class EvalTokenBody(Preferences):
    city: str
    budget: int = budget_field()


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
