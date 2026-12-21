"""Delivery time estimates. Pure functions.

- Distance: straight-line (haversine) distance in km from the user's city centre to the
  restaurant. The city centre is the mean lat and lng of that city's restaurants, because
  user addresses are free text and are not geocoded.
- Travel minutes = distance in km / 20 km/h * 60.
- Restaurant listing ETA = average prep_minutes of its dishes (rounded) + travel minutes.
- Order ETA = largest prep_minutes among the ordered dishes + travel minutes.
- Every result is rounded half up to whole minutes.
"""

import math

EARTH_RADIUS_KM = 6371.0
SPEED_KMH = 20


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def travel_minutes(km: float) -> float:
    return km / SPEED_KMH * 60


def round_half_up(value: float) -> int:
    return math.floor(value + 0.5)


def listing_eta(average_prep_minutes: float, km: float) -> int:
    return round_half_up(round_half_up(average_prep_minutes) + travel_minutes(km))


def order_eta(largest_prep_minutes: int, km: float) -> int:
    return round_half_up(largest_prep_minutes + travel_minutes(km))
