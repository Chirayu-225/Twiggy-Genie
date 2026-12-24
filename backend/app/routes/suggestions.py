"""Suggestions by time and weather. Logic lives in app.services.suggestions."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.clock import Clock, get_clock
from app.db import get_session
from app.models import User
from app.services import suggestions as service
from app.weather import MAX_C, MIN_C, Condition, Weather

router = APIRouter(tags=["suggestions"])


@router.get("/suggestions")
def suggestions(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
    temperature_c: float | None = Query(None, ge=MIN_C, le=MAX_C, allow_inf_nan=False),
    condition: Condition | None = None,
) -> service.SuggestionsOut:
    """The browser sends the weather of the city centre. Without both values, there is no weather."""
    weather = None
    if temperature_c is not None and condition is not None:
        weather = Weather(temperature_c=temperature_c, condition=condition)
    return service.suggest(session, user, clock(), weather)
