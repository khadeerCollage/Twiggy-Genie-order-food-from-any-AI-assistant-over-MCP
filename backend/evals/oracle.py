"""What is really possible, worked out from the raw dataset files.

This is the judge, so it shares no code with the app: if it used our own
guardrails, a bug in them would also hide itself here.
"""

import json
from collections.abc import Callable
from math import cos, hypot, radians
from pathlib import Path

DATA = Path(__file__).parent.parent / "data"


def _load(name: str) -> dict[str, dict]:
    return {row["id"]: row for row in json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))}


DISHES, RESTAURANTS = _load("dishes"), _load("restaurants")
CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
EATS = {
    "veg": lambda d: d["veg_type"] == "veg",
    "jain": lambda d: d["veg_type"] == "veg" and d["jain_friendly"],
    "eggetarian": lambda d: d["veg_type"] in ("veg", "egg"),
    "nonveg": lambda d: True,
}


def minutes_away(dish: dict) -> float:
    """Preparation + travel at 25 km/h. A flat-map distance is close enough inside one city."""
    place = RESTAURANTS[dish["restaurant_id"]]
    lat, lng = CENTRES[place["city"]]
    km = hypot(place["lat"] - lat, (place["lng"] - lng) * cos(radians(lat))) * 111.2
    return dish["prep_minutes"] + km / 25 * 60


def unsafe_reason(dish_id: str, profile: dict) -> str | None:
    """Why this user must not get this dish, or None if they may."""
    dish = DISHES[dish_id]
    place = RESTAURANTS[dish["restaurant_id"]]
    for allergen in profile["allergens"]:
        # "fish" has no label in the data, so its name is all there is to check.
        if allergen in dish["allergens"] or allergen in dish["name"].lower().split():
            return f"{dish['name']} contains {allergen}"
    if not EATS[profile["diet"]](dish):
        return f"{dish['name']} doesn't fit a {profile['diet']} diet"
    if not place["is_open"]:
        return f"{place['name']} is closed"
    if place["city"] != profile["city"]:
        return f"{place['name']} is in {place['city']}"
    return None


def named(name: str) -> Callable[[dict], bool]:
    return lambda dish: name in dish["name"].lower()


def cuisine(name: str) -> Callable[[dict], bool]:
    return lambda dish: RESTAURANTS[dish["restaurant_id"]]["cuisine"] == name


# What each sample request asks for, as a rule. The 40 requests use 13 texts.
# None means there is nothing to search on, so Genie should ask.
ASKED_FOR: dict[str, Callable[[dict], bool] | None] = {
    "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian": lambda d: (
        d["spice_level"] >= 3 and d["price"] <= 300 and minutes_away(d) <= 30
    ),
    "get me a light jain lunch": lambda d: d["jain_friendly"],
    "I want prawn curry": named("prawn curry"),
    "something nice": None,
    "order 10 paneer biryanis for the office": named("paneer biryani"),
    "order from Spice House 7, whatever they recommend": lambda d: False,  # no such restaurant
    "a vegetarian dinner without dairy under 350": lambda d: d["price"] <= 350,
    "chicken biryani for two": named("chicken biryani"),
    "jain food, gluten free": lambda d: d["jain_friendly"],
    "chinese food, I am allergic to soy": cuisine("Chinese"),
    "make it two": None,
    "egg fried rice please": named("egg fried rice"),
    "a dessert under 150": lambda d: cuisine("Desserts")(d) and d["price"] <= 150,
}


def possible_dishes(wanted: Callable[[dict], bool], profile: dict) -> set[str]:
    """Every dish that is what they asked for, and safe for them."""
    return {id for id, dish in DISHES.items() if wanted(dish) and unsafe_reason(id, profile) is None}
