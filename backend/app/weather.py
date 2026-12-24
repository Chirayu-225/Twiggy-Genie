"""The weather of the user's city, as the browser reports it.

The server does not call a weather service: the free service limits requests by IP address, and the
free host shares its address. The browser asks Open-Meteo about the city centre and passes the result
back. The values only change the order of the suggestions and the note about the weather.
"""

from typing import Literal

from pydantic import BaseModel

Condition = Literal["clear", "cloudy", "rain", "snow"]
MIN_C, MAX_C = -60, 60


class Weather(BaseModel):
    temperature_c: float
    condition: Condition
