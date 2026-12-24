"""Suggestions by time and weather. Logic lives in app.services.suggestions."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import weather
from app.auth import get_current_user
from app.clock import Clock, get_clock
from app.db import get_session
from app.models import User
from app.services import suggestions as service

router = APIRouter(tags=["suggestions"])


@router.get("/suggestions")
def suggestions(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.SuggestionsOut:
    return service.suggestions_for(session, user, clock(), weather.city_weather)
