"""Cart, confirmation and orders, including misuse and simultaneous calls.

D0001 Mysore Masala Dosa ₹343, D0005 Idli Sambar ₹286 and D0010 Lemon Rice ₹228 (peanut)
are all from R001 in Bengaluru.
"""

import asyncio
import json
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.db import new_session
from app.models import Confirmation, Order, Restaurant, User
from app.routers import ordering
from app.services import orders
from app.services.cart import lock_cart, second_yes_reasons
from app.services.errors import Refusal


def order(user, dish_id="D0001", quantity=1):
    user.add(dish_id, quantity)
    return user.place(user.preview()["confirmation_id"]).json()["order"]


# ---- Cart ----


def test_multi_turn_edits(shopper):
    user = shopper()
    user.add("D0001")
    assert user.add("D0001", 2, mode="set").json()["total"] == 686  # "make it two"
    user.add("D0001")
    assert user.cart() == {"D0001": 3}
    swapped = user.post("/cart/items", dish_id="D0005", replaces_dish_id="D0001").json()
    assert user.cart() == {"D0005": 3}  # "swap it" keeps the number
    assert swapped["total"] == 858
    user.add("D0005", 0)
    assert user.cart() == {}


@pytest.mark.parametrize(
    "diet, allergens, dish_id, reason",
    [
        ("veg", [], "D0002", "non-vegetarian"),
        ("veg", [], "D0165", "contains egg"),
        ("jain", [], "D0001", "not Jain-friendly"),
        ("eggetarian", [], "D0002", "non-vegetarian"),
        ("veg", ["peanuts"], "D0010", "contains peanut"),
        ("veg", ["gluten free"], "D0003", "contains gluten"),
        ("veg", ["nuts"], "D0003", "contains tree nut"),
        ("nonveg", ["eggs"], "D1501", "contains egg"),
        ("nonveg", [], "D0301", "is closed"),
        ("nonveg", [], "D1438", "can't deliver to Bengaluru"),
    ],
)
def test_unsafe_or_impossible_dishes_never_enter_the_cart(shopper, diet, allergens, dish_id, reason):
    user = shopper(diet, allergens=allergens)
    response = user.add(dish_id)
    assert response.status_code == 409
    assert reason in response.json()["detail"]
    assert user.cart() == {}


def test_allergy_said_in_chat_is_kept_even_when_the_dish_is_refused(shopper):
    user = shopper()
    assert user.add("D0010", avoid_allergens=["peanuts"]).status_code == 409
    assert user.add("D0010").status_code == 409  # the second try, without the argument


def test_new_allergy_flags_what_is_already_in_the_cart(shopper):
    user = shopper()
    user.add("D0010")
    cart = user.add("D0005", avoid_allergens=["peanut"]).json()
    assert "contains peanut" in next(i for i in cart["items"] if i["dish_id"] == "D0010")["problem"]
    assert user.post("/orders/preview").status_code == 409
    user.add("D0010", 0)
    assert user.preview()["cart"]["total"] == 286


def test_one_restaurant_per_cart(shopper):
    user = shopper()
    user.add("D0001")
    refused = user.add("D0453").json()  # R019
    assert refused["code"] == "OTHER_RESTAURANT" and "start_new_cart" in refused["detail"]
    user.add("D0453", start_new_cart=True)
    assert user.cart() == {"D0453": 1}


def test_bad_quantities_and_ids(shopper):
    user = shopper()
    assert user.add("D0001", -1).json()["code"] == "BAD_QUANTITY"
    assert user.add("D0001", 51).json()["code"] == "BAD_QUANTITY"
    assert user.add("D0001", 50).is_success
    assert user.add("D0001", 1).json()["code"] == "BAD_QUANTITY"
    assert user.add("D9999").status_code == 404
    assert user.add("D0005", 0).json()["code"] == "NOT_IN_CART"
    swap = user.post("/cart/items", dish_id="D0005", replaces_dish_id="D0002")
    assert swap.json()["code"] == "NOT_IN_CART"
    assert user.cart() == {"D0001": 50}


# ---- Confirmation ----


def test_normal_order(shopper):
    user = shopper(budget=500)
    user.add("d0001")
    preview = user.preview()
    assert not preview["requires_second_confirmation"]
    assert user.get("/orders").json() == []  # a preview is not an order
    placed = user.place(preview["confirmation_id"]).json()
    assert placed["order_placed"] and placed["order"]["total"] == 343
    assert placed["order"]["deliver_to"] == "City centre, Bengaluru"
    assert user.cart() == {}


def test_ids_that_must_not_work(shopper, in_db):
    user, other = shopper(), shopper()
    user.add("D0001")
    other.add("D0001")
    theirs = other.preview()["confirmation_id"]
    answers = [user.place(id).json() for id in ("", "made-up", theirs)]
    assert {a["code"] for a in answers} == {"INVALID_CONFIRMATION"}
    assert len({a["detail"] for a in answers}) == 1  # nobody can tell a real id from a fake

    stale = user.preview()["confirmation_id"]
    user.add("D0001")
    assert user.place(stale).json()["code"] == "CART_CHANGED"

    expired = user.preview()["confirmation_id"]
    past = datetime.now(timezone.utc) - timedelta(seconds=1)
    in_db(update(Confirmation).where(Confirmation.id == expired).values(expires_at=past))
    assert user.place(expired).json()["code"] == "CONFIRMATION_EXPIRED"
    assert user.get("/orders").json() == []


def test_used_id_names_the_existing_order(shopper):
    user = shopper()
    user.add("D0001")
    id = user.preview()["confirmation_id"]
    order_id = user.place(id).json()["order"]["order_id"]
    again = user.place(id).json()
    assert again["code"] == "ALREADY_PLACED" and str(order_id) in again["detail"]
    assert len(user.get("/orders").json()) == 1


def test_changing_the_profile_cancels_the_preview(shopper):
    user = shopper()
    user.add("D0001")
    id = user.preview()["confirmation_id"]
    profile = user.get("/profile").json() | {"address": "221B Baker Street"}
    user.client.put("/api/profile", json=profile, headers=user.headers)
    assert user.place(id).json()["code"] == "CART_CHANGED"


def test_restaurant_that_closes_after_the_preview(shopper, in_db):
    user = shopper()
    user.add("D0001")
    id = user.preview()["confirmation_id"]
    in_db(update(Restaurant).where(Restaurant.id == "R001").values(is_open=False))
    try:
        answer = user.place(id).json()
    finally:
        in_db(update(Restaurant).where(Restaurant.id == "R001").values(is_open=True))
    assert answer["code"] == "NOT_ALLOWED" and "closed" in answer["detail"]


def test_simultaneous_clicks_make_one_order(client, shopper):
    user = shopper()
    user.add("D0001")
    id = user.preview()["confirmation_id"]
    user_id = client.portal.call(owner_of, id)

    async def click(db):
        async with db:  # like a real request: always closes, which releases the lock
            try:
                return (await orders.place_order(db, user_id, id)).status
            except Refusal as refusal:
                return refusal.code

    async def many():
        sessions = [new_session() for _ in range(8)]
        # Connect them all first. Otherwise the first click finishes while the
        # others are still connecting, and nothing really happens at once.
        await asyncio.gather(*(db.connection() for db in sessions))
        return await asyncio.gather(*(click(db) for db in sessions))

    assert Counter(client.portal.call(many)) == {"placed": 1, "ALREADY_PLACED": 7}
    assert len(user.get("/orders").json()) == 1


def test_placing_waits_for_any_other_change_to_the_same_cart(client, shopper):
    """The test above depends on timing. This one proves the lock is really there."""
    user = shopper()
    user.add("D0001")
    id = user.preview()["confirmation_id"]
    user_id = client.portal.call(owner_of, id)

    async def place():
        async with new_session() as db:
            return (await orders.place_order(db, user_id, id)).status

    async def scenario():
        async with new_session() as other_request:
            await lock_cart(other_request, user_id)
            placing = asyncio.create_task(place())
            await asyncio.sleep(0.4)
            had_to_wait = not placing.done()
            await other_request.commit()  # lets go of the lock
        return had_to_wait, await placing

    assert client.portal.call(scenario) == (True, "placed")


async def owner_of(confirmation_id):
    async with new_session() as db:
        return (await db.get(Confirmation, confirmation_id)).user_id


# ---- Money ----


def test_the_limit_is_above_2000_not_at_2000():
    assert second_yes_reasons(User(budget=None), 2000) == []
    assert len(second_yes_reasons(User(budget=None), 2001)) == 1
    assert second_yes_reasons(User(budget=500), 500) == []
    assert len(second_yes_reasons(User(budget=500), 2001)) == 2


@pytest.mark.parametrize("profile, quantity", [({}, 6), ({"budget": 300}, 1)])  # ₹2,058, and ₹343 on a ₹300 budget
def test_big_or_over_budget_orders_need_two_yeses(shopper, profile, quantity):
    user = shopper(**profile)
    user.add("D0001", quantity)
    preview = user.preview()
    assert preview["requires_second_confirmation"]
    first = user.place(preview["confirmation_id"]).json()
    assert first["order_placed"] is False and first["order"] is None
    assert user.get("/orders").json() == []
    # The first id can't be used twice to get round it.
    assert user.place(preview["confirmation_id"]).json()["code"] == "USE_NEWER_ID"
    # An AI that previews again gets the same second id, not an endless loop.
    assert user.preview()["confirmation_id"] == first["confirmation_id"]
    second = user.place(first["confirmation_id"]).json()
    assert second["order_placed"] is True


def test_second_id_is_also_cancelled_by_a_cart_change(shopper):
    user = shopper()
    user.add("D0001", 6)
    second = user.place(user.preview()["confirmation_id"]).json()["confirmation_id"]
    user.add("D0001", 10)
    assert user.place(second).json()["code"] == "CART_CHANGED"


def test_limit_the_user_stated_is_a_hard_stop(shopper):
    user = shopper()
    user.add("D0001")
    assert user.post("/orders/preview", max_total=300).json()["code"] == "OVER_LIMIT"
    assert user.preview(max_total=343)
    assert shopper().post("/orders/preview").json()["code"] == "EMPTY_CART"


# ---- After ordering ----


def test_tracking_and_cancelling(shopper, in_db):
    user = shopper()
    first = order(user)
    assert first["status"] == "PLACED" and first["can_cancel"]
    cancelled = user.post(f"/orders/{first['order_id']}/cancel").json()
    assert cancelled["status"] == "CANCELLED" and not cancelled["can_cancel"]
    assert user.post(f"/orders/{first['order_id']}/cancel").json()["code"] == "ALREADY_CANCELLED"

    second = order(user)
    earlier = datetime.now(timezone.utc) - timedelta(seconds=250)
    in_db(update(Order).where(Order.id == second["order_id"]).values(placed_at=earlier))
    assert user.get(f"/orders/{second['order_id']}").json()["status"] == "OUT_FOR_DELIVERY"
    assert user.post(f"/orders/{second['order_id']}/cancel").json()["code"] == "TOO_LATE"
    assert [o["order_id"] for o in user.get("/orders").json()] == [second["order_id"], first["order_id"]]


def test_orders_are_private(shopper):
    mine = order(shopper())["order_id"]
    stranger = shopper()
    assert stranger.get(f"/orders/{mine}").status_code == 404
    assert stranger.post(f"/orders/{mine}/cancel").status_code == 404
    assert stranger.get("/orders/99999999999").status_code == 404
    assert stranger.get("/orders").json() == []


def test_rules_said_in_chat_stay_until_the_user_lifts_them(shopper):
    user = shopper("nonveg")
    user.add("D0001", avoid_allergens=["peanut"], diet="veg")
    assert user.add("D0002").status_code == 409  # vegetarian for this meal
    user.place(user.preview()["confirmation_id"])
    assert user.add("D0010").status_code == 409  # still allergic
    assert user.add("D0002").status_code == 409  # and still vegetarian
    user.client.delete("/api/cart/rules", headers=user.headers)  # the user clears it
    assert user.add("D0010").is_success and user.add("D0002").is_success


def test_login_is_needed(client):
    for path in ("/restaurants", "/restaurants/R001/menu", "/cart", "/orders", "/orders/1"):
        assert client.get(f"/api{path}").status_code == 401
    for path in ("/cart/items", "/orders/preview", "/orders", "/orders/1/cancel"):
        assert client.post(f"/api{path}", json={}).status_code == 401


def test_live_tracking_pushes_each_change_and_then_stops(shopper, in_db, monkeypatch):
    user = shopper()
    placed = order(user)
    # The clock jumps 100 seconds at every check, instead of us waiting.
    monkeypatch.setattr(ordering, "CHECK_EVERY", 0)
    start, checks = datetime.fromisoformat(placed["placed_at"]), []

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            checks.append(1)
            return start + timedelta(seconds=100 * (len(checks) - 2))

    monkeypatch.setattr(orders, "datetime", Clock)
    stream = user.get(f"/orders/{placed['order_id']}/events").text
    statuses = [json.loads(line[6:])["status"] for line in stream.splitlines() if line.startswith("data: ")]
    assert statuses == ["PLACED", "ACCEPTED", "PREPARING", "DELIVERED"]
    assert shopper().get(f"/orders/{placed['order_id']}/events").status_code == 404
