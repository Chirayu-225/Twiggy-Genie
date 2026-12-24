"""Current weather from Open-Meteo: free, no key. The app works without it.

Only the centre of the city is sent, never a user's address. A failure gives None, and the UI then
shows no weather. Both results are kept for a while, so a slow service cannot slow every request.
"""

import logging
import time
from collections.abc import Callable
from typing import Literal

import httpx
from pydantic import BaseModel

logger = logging.getLogger(__name__)

URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT_SECONDS = 1.5  # to connect, and again for each wait on data
KEEP_SECONDS = 15 * 60
KEEP_FAILURE_SECONDS = 2 * 60


class Weather(BaseModel):
    temperature_c: float
    condition: Literal["clear", "cloudy", "rain", "snow"]


def condition(code: int) -> str:
    """The WMO weather code in one word. Drizzle, showers and thunderstorms count as rain."""
    if 71 <= code <= 77 or code in (85, 86):
        return "snow"
    if code >= 51:
        return "rain"
    return "clear" if code <= 1 else "cloudy"


def fetch(lat: float, lng: float, transport: httpx.BaseTransport | None = None) -> Weather:
    with httpx.Client(timeout=TIMEOUT_SECONDS, transport=transport) as client:
        response = client.get(URL, params={"latitude": round(lat, 2), "longitude": round(lng, 2),
                                           "current": "temperature_2m,weather_code"})
    response.raise_for_status()
    now = response.json()["current"]
    return Weather(temperature_c=now["temperature_2m"], condition=condition(int(now["weather_code"])))


_cache: dict[str, tuple[float, Weather | None]] = {}  # city -> (kept until, weather)


def city_weather(city: str, centre: tuple[float, float], *, clock: Callable[[], float] = time.monotonic) -> Weather | None:
    kept = _cache.get(city)
    if kept and kept[0] > clock():
        return kept[1]
    try:
        weather = fetch(*centre)
    except Exception as error:  # any reason counts: network, bad status, a changed reply
        logger.warning("No weather for %s: %s", city, type(error).__name__)
        weather = None
    _cache[city] = (clock() + (KEEP_SECONDS if weather else KEEP_FAILURE_SECONDS), weather)
    return weather
