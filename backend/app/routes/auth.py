"""Signup and login."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User
from app.security import hash_password, hash_token, new_token, verify_password
from app.users import create_user

router = APIRouter(prefix="/auth", tags=["auth"])

# Used when the email is unknown, so both login failures take the same time.
DUMMY_HASH = hash_password("not-a-real-password")


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        value = value.strip().lower()
        name, at, domain = value.partition("@")
        if not (name and at and "." in domain) or "@" in domain or any(c.isspace() for c in value):
            raise ValueError("Not a valid email address")
        return value


class SignupBody(Credentials):
    password: str = Field(min_length=8, max_length=128)


class TokenResponse(BaseModel):
    token: str


@router.post("/signup", status_code=201)
def signup(body: SignupBody, session: Session = Depends(get_session)) -> TokenResponse:
    taken = HTTPException(409, "Email already registered")
    if session.scalar(select(User.id).where(User.email == body.email)) is not None:
        raise taken
    try:
        token = create_user(session, email=body.email, password_hash=hash_password(body.password))
        session.commit()
    except IntegrityError:  # two signups with the same email at the same moment
        session.rollback()
        raise taken from None
    return TokenResponse(token=token)


@router.post("/login")
def login(body: Credentials, session: Session = Depends(get_session)) -> TokenResponse:
    user = session.scalar(select(User).where(User.email == body.email))
    stored = user.password_hash if user and user.password_hash else DUMMY_HASH
    if not verify_password(body.password, stored) or user is None:
        raise HTTPException(401, "Wrong email or password")
    token = new_token()
    user.token_hash = hash_token(token)  # the old token stops working
    session.commit()
    return TokenResponse(token=token)
