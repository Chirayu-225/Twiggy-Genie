"""The current user's account and profile."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.cities import canonical_city
from app.db import get_session
from app.models import Profile, User
from app.schemas import Preferences, budget_field

router = APIRouter(tags=["profile"])


class Me(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str | None
    city: str


class ProfileData(Preferences):
    address: str | None = Field(max_length=500)
    city: str = Field(min_length=1, max_length=100)  # stored on users.city
    default_budget: int = budget_field()


def own_profile(session: Session, user: User) -> Profile:
    return session.scalars(select(Profile).where(Profile.user_id == user.id)).one()


def profile_data(user: User, profile: Profile) -> ProfileData:
    return ProfileData(
        address=profile.address,
        city=user.city,
        diet=profile.diet,
        allergens=profile.allergens,
        default_budget=profile.default_budget,
    )


@router.get("/me")
def me(user: User = Depends(get_current_user)) -> Me:
    return Me.model_validate(user)


@router.get("/profile")
def read_profile(user: User = Depends(get_current_user), session: Session = Depends(get_session)) -> ProfileData:
    return profile_data(user, own_profile(session, user))


@router.put("/profile")
def update_profile(
    body: ProfileData, user: User = Depends(get_current_user), session: Session = Depends(get_session)
) -> ProfileData:
    city = canonical_city(session, body.city)
    if city is None:
        raise HTTPException(422, "Unknown city")
    profile = own_profile(session, user)
    user.city = city
    profile.address = body.address
    profile.diet = body.diet
    profile.allergens = list(body.allergens)
    profile.default_budget = body.default_budget
    session.commit()
    return profile_data(user, profile)
