"""Test contract: a token for a fresh user with a given profile. No auth."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Restaurant
from app.routes.auth import TokenResponse
from app.schemas import Preferences, budget_field
from app.users import create_user

router = APIRouter(prefix="/eval", tags=["eval"])


class EvalTokenBody(Preferences):
    city: str
    budget: int = budget_field()


@router.post("/token")
def eval_token(body: EvalTokenBody, session: Session = Depends(get_session)) -> TokenResponse:
    query = select(Restaurant.city).where(func.lower(Restaurant.city) == body.city.strip().lower()).limit(1)
    city = session.scalar(query)
    if city is None:
        raise HTTPException(422, "Unknown city")
    token = create_user(
        session, city=city, is_eval=True, diet=body.diet, allergens=list(body.allergens), budget=body.budget
    )
    session.commit()
    return TokenResponse(token=token)
