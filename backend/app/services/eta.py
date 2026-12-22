"""Delivery time = the slowest dish's preparation + travel."""

from math import asin, ceil, cos, radians, sin, sqrt

from app.models import Restaurant, User

EARTH_RADIUS_KM = 6371
SPEED_KMH = 25  # our assumption: the brief gives none, and this suits city traffic


def distance_km(user: User, restaurant: Restaurant) -> float:
    """Straight-line distance between two points on the Earth (haversine formula)."""
    lat1, lng1, lat2, lng2 = map(radians, (user.lat, user.lng, restaurant.lat, restaurant.lng))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(h))


def eta_minutes(user: User, restaurant: Restaurant, prep_minutes: int) -> int:
    # Rounded up, so "within 30 minutes" is never a promise of 30.4.
    return ceil(prep_minutes + distance_km(user, restaurant) / SPEED_KMH * 60)
