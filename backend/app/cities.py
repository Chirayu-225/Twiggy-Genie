"""City names come from the restaurants table, so the 6 cities are never hard-coded."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Restaurant


def canonical_city(session: Session, name: str) -> str | None:
    """Return the stored spelling of a city (any letter case accepted), or None if unknown."""
    query = select(Restaurant.city).where(func.lower(Restaurant.city) == name.strip().lower()).limit(1)
    return session.scalar(query)


_centres: dict[str, tuple[float, float]] = {}


def city_centre(session: Session, city: str) -> tuple[float, float]:
    """Mean lat and lng of the city's restaurants. Restaurant data never changes, so it is cached."""
    if not _centres:
        query = select(Restaurant.city, func.avg(Restaurant.lat), func.avg(Restaurant.lng)).group_by(Restaurant.city)
        _centres.update({name: (float(lat), float(lng)) for name, lat, lng in session.execute(query)})
    return _centres[city]
