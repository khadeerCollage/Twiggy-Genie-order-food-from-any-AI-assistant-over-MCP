"""Your usual, and suggestions for the time of day."""

from datetime import datetime

import pytest
from sqlalchemy import update

from app.models import Restaurant
from app.services.suggestions import INDIA, meal_at
from tests.test_genie import PREVIEW, ai, talk  # noqa: F401  (fixtures)


def order(user, *dishes):
    for dish_id, quantity in dishes:
        user.add(dish_id, quantity)
    return user.place(user.preview()["confirmation_id"]).json()["order"]["order_id"]


def usual(user):
    return [(dish["dish_id"], dish["times_ordered"]) for dish in user.get("/suggestions").json()["usual"]]


def test_usual_counts_orders_not_quantity(shopper):
    user = shopper()
    assert usual(user) == []
    order(user, ("D0001", 1))
    order(user, ("D0001", 1), ("D0010", 1))
    order(user, ("D0005", 5))
    assert usual(user) == [("D0001", 2), ("D0005", 1), ("D0010", 1)]  # a tie: newest first


def test_cancelled_orders_are_not_a_habit(shopper):
    user = shopper()
    user.post(f"/orders/{order(user, ('D0001', 1))}/cancel")
    assert usual(user) == []


def test_usual_is_checked_again_for_safety(shopper, in_db):
    user = shopper()
    order(user, ("D0010", 1), ("D0005", 1))  # Lemon Rice has peanuts
    profile = user.get("/profile").json() | {"allergens": ["peanut"]}
    user.client.put("/api/profile", json=profile, headers=user.headers)
    assert usual(user) == [("D0005", 1)]
    in_db(update(Restaurant).where(Restaurant.id == "R001").values(is_open=False))
    try:
        assert usual(user) == []
    finally:
        in_db(update(Restaurant).where(Restaurant.id == "R001").values(is_open=True))


def test_usual_is_private(shopper):
    order(shopper(), ("D0001", 1))
    assert usual(shopper()) == []


@pytest.mark.parametrize(
    "hour, meal",
    [(0, "late night"), (4, "late night"), (5, "breakfast"), (10, "breakfast"), (11, "lunch"), (15, "lunch"),
     (16, "evening snacks"), (19, "dinner"), (22, "dinner"), (23, "late night")],
)  # fmt: skip
def test_meal_follows_the_clock_in_india(hour, meal):
    assert meal_at(datetime(2026, 12, 25, hour, 30, tzinfo=INDIA))[0] == meal


def test_meal_uses_indian_time_on_any_server():
    assert meal_at(datetime.fromisoformat("2026-12-25T02:00:00+00:00"))[0] == "breakfast"  # 7:30 in India


def test_popular_dishes_are_safe_real_and_different(shopper):
    for diet, city in (("jain", "Mumbai"), ("veg", "Hyderabad"), ("nonveg", "Delhi")):
        popular = shopper(diet, city=city, allergens=["peanut", "dairy"]).get("/suggestions").json()["popular"]
        assert len({dish["name"].split(" (")[0] for dish in popular}) == len(popular)
        for dish in popular:
            assert not {"peanut", "dairy"} & set(dish["allergens"])
            assert diet == "nonveg" or dish["veg_type"] == "veg"


def test_the_usual_is_not_repeated_as_popular(shopper):
    user = shopper()
    first = user.get("/suggestions").json()["popular"][0]["dish_id"]
    order(user, (first, 1))
    after = user.get("/suggestions").json()
    assert after["usual"][0]["dish_id"] == first
    assert first not in [dish["dish_id"] for dish in after["popular"]]


def test_genie_knows_the_usual(talk, ai):  # noqa: F811
    user = talk()
    user.say("the usual", "I don't know your usual yet.")
    assert "Usual dishes: none" in ai.seen[-1][0][0]["content"]
    order(user, ("D0001", 1))
    turn = user.say("the usual", [("add_to_cart", {"dish_id": "D0001"})], [PREVIEW])
    assert "Usual dishes: Mysore Masala Dosa (D0001) from Chaat Hub 1, ordered 1 times" in ai.seen[-1][0][0]["content"]
    assert turn.outcome == "preview"
