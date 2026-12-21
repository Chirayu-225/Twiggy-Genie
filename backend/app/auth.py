"""Bearer token check. Used by the API now and by the MCP server later."""

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User
from app.security import hash_token

bearer = HTTPBearer(auto_error=False)


def find_user_by_token(session: Session, token: str) -> User | None:
    return session.scalar(select(User).where(User.token_hash == hash_token(token)))


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: Session = Depends(get_session),
) -> User:
    user = find_user_by_token(session, credentials.credentials) if credentials else None
    if user is None:
        raise HTTPException(401, "Missing or wrong token", headers={"WWW-Authenticate": "Bearer"})
    return user
