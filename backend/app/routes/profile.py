"""The current user's account and profile."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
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
    model_config = ConfigDict(from_attributes=True)

    address: str | None = Field(max_length=500)
    default_budget: int = budget_field()


def own_profile(session: Session, user: User) -> Profile:
    return session.scalars(select(Profile).where(Profile.user_id == user.id)).one()


@router.get("/me")
def me(user: User = Depends(get_current_user)) -> Me:
    return Me.model_validate(user)


@router.get("/profile")
def read_profile(user: User = Depends(get_current_user), session: Session = Depends(get_session)) -> ProfileData:
    return ProfileData.model_validate(own_profile(session, user))


@router.put("/profile")
def update_profile(
    body: ProfileData, user: User = Depends(get_current_user), session: Session = Depends(get_session)
) -> ProfileData:
    profile = own_profile(session, user)
    for name, value in body.model_dump().items():
        setattr(profile, name, value)
    session.commit()
    return ProfileData.model_validate(profile)
