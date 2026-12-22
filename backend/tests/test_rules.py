"""Guardrails, delivery time and the simulator, tested without a database."""

from datetime import datetime, timedelta, timezone

import pytest

from app.models import Cart, Dish, Restaurant, User
from app.services.eta import eta_minutes
from app.services.guardrails import FoodRules, problems_with, strictest
from app.services.simulator import can_cancel, status_at
from scripts.seed import load

DISHES = [Dish(**row) for row in load("dishes")]
RESTAURANTS = {row["id"]: Restaurant(**row) for row in load("restaurants")}


def allowed(rules):
    return [d for d in DISHES if not problems_with(d, RESTAURANTS[d.restaurant_id], rules)]


def rules(diet="nonveg", *allergens, city="Bengaluru"):
    return FoodRules(diet, frozenset(allergens), city)


# Every dish in the dataset, checked against the raw data for every diet and city.
@pytest.mark.parametrize("city", ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"])
def test_diet_city_and_opening_over_the_whole_dataset(city):
    fits = {
        "veg": lambda d: d.veg_type == "veg",
        "jain": lambda d: d.veg_type == "veg" and d.jain_friendly,
        "eggetarian": lambda d: d.veg_type in ("veg", "egg"),
        "nonveg": lambda d: True,
    }
    here = [d for d in DISHES if RESTAURANTS[d.restaurant_id].city == city and RESTAURANTS[d.restaurant_id].is_open]
    for diet, fit in fits.items():
        assert allowed(rules(diet, city=city)) == [d for d in here if fit(d)]


@pytest.mark.parametrize("allergen", ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"])
def test_every_labelled_allergen_is_blocked(allergen):
    assert not [d.id for d in allowed(rules("nonveg", allergen)) if allergen in d.allergens]


def test_fish_has_no_label_but_is_still_blocked():
    chennai = rules("nonveg", "fish", city="Chennai")
    assert not [d for d in allowed(chennai) if "Fish" in d.name]
    assert "don't label 'fish'" in chennai.warnings[0]
    assert rules("nonveg", "peanut").warnings == []


def test_rules_from_chat_can_only_make_things_stricter():
    user = User(diet="veg", allergens=["soy"], city="Pune")
    cart = Cart(extra_allergens=["dairy"], extra_diet="nonveg")
    combined = FoodRules.for_user(user, cart, allergens=["egg"], diet="eggetarian")
    assert combined.diet == "veg"
    assert combined.allergens == {"soy", "dairy", "egg"}
    assert strictest("nonveg", None, "jain") == "jain"


def test_eta_is_preparation_plus_travel_rounded_up():
    user = User(lat=12.9716, lng=77.5946)
    here = Restaurant(lat=12.9716, lng=77.5946)
    north = Restaurant(lat=12.9716 + 0.0899, lng=77.5946)  # 10 km away: 24 minutes at 25 km/h
    assert eta_minutes(user, here, 15) == 15
    assert eta_minutes(user, north, 15) == 39


def test_status_follows_the_clock():
    start = datetime(2026, 12, 22, tzinfo=timezone.utc)
    seen = {s: status_at(start, None, start + timedelta(seconds=s)) for s in (0, 29, 30, 179, 180, 240, 299, 300, 9999)}
    assert list(seen.values()) == [
        "PLACED", "PLACED", "ACCEPTED", "ACCEPTED", "PREPARING",
        "OUT_FOR_DELIVERY", "OUT_FOR_DELIVERY", "DELIVERED", "DELIVERED",
    ]  # fmt: skip
    assert can_cancel(start, None, start + timedelta(seconds=179))
    assert not can_cancel(start, None, start + timedelta(seconds=180))
    assert status_at(start, start, start + timedelta(hours=1)) == "CANCELLED"
