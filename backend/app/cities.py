"""City names come from the restaurants table, so the 6 cities are never hard-coded."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Restaurant


def canonical_city(session: Session, name: str) -> str | None:
    """Return the stored spelling of a city (any letter case accepted), or None if unknown."""
    query = select(Restaurant.city).where(func.lower(Restaurant.city) == name.strip().lower()).limit(1)
    return session.scalar(query)
