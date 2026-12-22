"""Every bug that two independent reviewers proved, with their exact inputs."""

import json

import pytest

from tests.test_genie import ADD, NOTHING, PREVIEW, SEARCH, ai, talk  # noqa: F401  (fixtures)

# ---- Allergies ----


@pytest.mark.parametrize(
    "allergens, dish_id",
    [(["peanut, gluten"], "D0010"), (["treenuts"], "D0003"), (["tree nuts & peanuts"], "D0010")],
)
def test_no_spelling_lets_an_allergen_through(assistant, allergens, dish_id):
    assert "NOT_ALLOWED" in assistant(allergens=allergens).ask("add_to_cart", dish_id=dish_id)["error"]
    assert "NOT_ALLOWED" in assistant().ask("add_to_cart", dish_id=dish_id, avoid_allergens=allergens)["error"]


@pytest.mark.parametrize("allergens, dish_id", [(["crustaceans"], "D2380"), (["fish and shellfish"], "D2386")])
def test_seafood_words(assistant, allergens, dish_id):
    ai = assistant("nonveg", city="Chennai", allergens=allergens)  # noqa: F811
    assert "NOT_ALLOWED" in ai.ask("add_to_cart", dish_id=dish_id)["error"]


def test_an_allergy_given_only_to_the_search_is_remembered(assistant):
    ai = assistant()  # noqa: F811
    ai.ask("search_restaurants", query="rice", avoid_allergens=["peanut"])
    assert "contains peanut" in ai.ask("add_to_cart", dish_id="D0010")["error"]


def test_eval_token_accepts_allergies_as_a_name(client):
    token = client.post("/api/eval/token", json={"diet": "veg", "allergies": ["peanut"]}).json()["token"]
    profile = client.get("/api/profile", headers={"Authorization": f"Bearer {token}"}).json()
    assert profile["allergens"] == ["peanut"]


def test_web_api_refuses_a_misspelt_allergy_field(shopper):
    assert shopper().add("D0010", allergies=["peanut"]).status_code == 422


# ---- Search ----


@pytest.mark.parametrize(
    "city, query, same_as",
    [
        ("Delhi", "jain food, gluten free", {"diet": "jain", "avoid_allergens": ["gluten"]}),
        ("Delhi", "paneer, spicy", {"query": "paneer", "min_spice": 3}),
        ("Delhi", "a dessert under 150", {"query": "dessert", "max_price": 150}),
        ("Delhi", "something spicy under 300", {"min_spice": 3, "max_price": 300}),
        ("Delhi", "less spicy paneer", {"query": "paneer", "max_spice": 2}),
        ("Delhi", "very spicy", {"min_spice": 3}),
        ("Delhi", "pure veg", {"veg_only": True}),
        ("Delhi", "eggless dessert", {"query": "dessert", "avoid_allergens": ["egg"]}),
        ("Mumbai", "get me a light jain lunch", {"max_spice": 2, "diet": "jain"}),
        ("Hyderabad", "chicken biryani for two", {"query": "chicken biryani"}),
        ("Hyderabad", "idly", {"query": "idli"}),
        ("Hyderabad", "dosa in 30 minutes", {"query": "dosa", "max_eta_minutes": 30}),
    ],
)
def test_ordinary_sentences_find_food(assistant, city, query, same_as):
    # A new user each time, because a search remembers allergies.
    found = assistant("nonveg", city=city).ask("search_restaurants", query=query, limit=20)
    expected = assistant("nonveg", city=city).ask("search_restaurants", limit=20, **same_as)
    assert found["matching_dishes"] == expected["matching_dishes"] > 0


def test_non_veg_means_meat(assistant):
    ai = assistant("nonveg", city="Hyderabad")  # noqa: F811
    for query in ("non-veg biryani", "non veg", "nonveg biryani"):
        places = ai.ask("search_restaurants", query=query, limit=20)["restaurants"]
        assert places and {dish["veg_type"] for place in places for dish in place["dishes"]} == {"nonveg"}


@pytest.mark.parametrize("query", ["Chaat Hub 1 menu", "the Chaat Hub 1", "Chaat Hub 1 restaurant", "food from Chaat Hub 1"])
def test_an_open_restaurant_is_never_called_closed(assistant, query):
    places = assistant().ask("search_restaurants", query=query)["restaurants"]
    assert [place["restaurant_id"] for place in places] == ["R001"]


def test_dish_from_a_named_restaurant(assistant):
    ai = assistant()  # noqa: F811
    [place] = ai.ask("search_restaurants", query="masala dosa from Chaat Hub 1")["restaurants"]
    assert place["restaurant_id"] == "R001" and all("Masala Dosa" in dish["name"] for dish in place["dishes"])
    # A place that doesn't exist must not be ignored.
    assert ai.ask("search_restaurants", query="masala dosa from Spice House 7")["restaurants"] == []


@pytest.mark.parametrize("city, name", [("Bengaluru", "Sweet Junction 91"), ("Delhi", "Sweet Kitchen 39")])
def test_a_closed_restaurant_is_called_closed(assistant, city, name):
    assert f"closed now: {name}" in assistant(city=city).ask("search_restaurants", query=name)["message"]


def test_menu_by_name(assistant):
    assert assistant().ask("get_menu", restaurant_id="chaat hub 1")["restaurant"]["restaurant_id"] == "R001"


# ---- Genie ----


def test_haan_do_kar_do_means_make_it_two(talk, ai):  # noqa: F811
    user = talk()
    user.say("dosa", [ADD], [PREVIEW])
    make_two = ("add_to_cart", {"dish_id": "D0001", "quantity": 2, "mode": "set"})
    assert user.say("haan do kar do", [make_two], [PREVIEW]).outcome == "preview"
    assert user.orders() == []


def test_objection_is_all_or_nothing_and_never_stops_a_removal(talk, ai):  # noqa: F811
    user = talk()
    idli = ("add_to_cart", {"dish_id": "D0005"})
    user.say("two things", [NOTHING], [SEARCH], [ADD, idli], [ADD, idli], [PREVIEW])
    assert user.cart() == {"D0001": 1, "D0005": 1}
    user.say("remove the dosa", [NOTHING], [("add_to_cart", {"dish_id": "D0001", "quantity": 0})], "Removed.")
    assert user.cart() == {"D0005": 1}


def test_the_ai_cannot_cancel_an_order_on_its_own(talk, ai):  # noqa: F811
    user = talk()
    user.say("dosa", [ADD], [PREVIEW])
    user.say("yes")
    user.say("hello", [("cancel_order", {})], "Hi!")
    assert user.orders()[0]["status"] == "PLACED" and "cancel_order" not in ai.seen[-1][1]
    user.say("please cancel it", [("cancel_order", {})], "Cancelled.")
    assert user.orders()[0]["status"] == "CANCELLED"


@pytest.mark.parametrize("message", ["ok get me the dosa anyway", "fine, 343 is ok", "increase my limit to 400"])
def test_a_price_limit_is_not_a_trap(talk, ai, message):  # noqa: F811
    user = talk()
    user.say("dosa under 300", [ADD], [PREVIEW], "It costs ₹343.")
    assert user.say(message, [PREVIEW]).outcome == "preview"


# ---- Odd input ----


@pytest.mark.parametrize(
    "body",
    [{"diet": "veg", "allergens": ["a\x00"]}, {"diet": "\ud800"}, {"diet": "veg", "city": "\ud800"},
     {"diet": "veg", "allergens": ["\udfff"]}, {"diet": "veg", "allergens": ["x" * 2_000_000]}],
)  # fmt: skip
def test_unstorable_text_is_refused_not_a_crash(client, body):
    response = client.post("/api/eval/token", content=json.dumps(body), headers={"Content-Type": "application/json"})
    assert response.status_code == 422 and len(response.text) < 1000


def test_order_numbers_out_of_range(shopper, assistant):
    user = shopper()
    user.add("D0001")
    user.place(user.preview()["confirmation_id"])
    for number in (0, -1, -(2**40), 2**40):
        for path in (f"/orders/{number}", f"/orders/{number}/events"):
            assert user.get(path).json()["detail"] == f"You have no order {number}."
        assert user.post(f"/orders/{number}/cancel").status_code == 404
    assert "ORDER_NOT_FOUND" in assistant().ask("track_order", order_id=-(2**40))["error"]


def test_nulls_from_ai_clients_mean_not_given(assistant):
    ai = assistant()  # noqa: F811
    nothing = {"veg_only": None, "limit": None, "sort_by": None, "query": None, "diet": ""}
    assert ai.ask("search_restaurants", **nothing)["matching_dishes"] > 0
    assert ai.ask("add_to_cart", dish_id="D0001", mode=None, start_new_cart=None, diet="")["item_count"] == 1


def test_swapping_a_dish_for_itself_changes_nothing(shopper):
    user = shopper()
    user.add("D0001", 3)
    user.post("/cart/items", dish_id="D0001", replaces_dish_id="D0001")
    assert user.cart() == {"D0001": 3}


# ---- Accounts ----


def test_an_assistants_token_can_order_but_not_loosen_the_rules(client, shopper):
    client.post("/api/auth/guest")
    token = client.post("/api/mcp-token").json()["token"]
    client.cookies.clear()
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/cart", headers=headers).is_success
    profile = client.get("/api/profile", headers=headers).json()
    assert client.put("/api/profile", json=profile, headers=headers).status_code == 403
    assert client.delete("/api/cart/rules", headers=headers).status_code == 403
    assert client.post("/api/mcp-token", headers=headers).status_code == 403


def test_one_account_cannot_be_guessed_from_many_addresses(client):
    guess = {"email": "target@example.com", "password": "guess"}
    codes = []
    for i in range(31):
        from app.routers import auth

        auth.login_limit.hits.clear()  # as if each guess came from a new address
        codes.append(client.post("/api/auth/login", json=guess).status_code)
    assert codes == [401] * 30 + [429]


def test_bad_email_gets_a_human_message(client):
    body = {"email": "test@test", "password": "x"}
    assert "Enter a full email address" in client.post("/api/auth/login", json=body).json()["detail"]


def test_many_judges_from_one_address_can_enter(client):
    assert {client.post("/api/auth/guest").status_code for _ in range(40)} == {201}
