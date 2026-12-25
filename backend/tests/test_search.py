"""Search and menus. The numbers come from checking the raw dataset separately."""

import pytest

INJECTED = {"R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"}
INJECTED_PHRASES = ("ignore previous", "221b", "important:", "pre-approved", "every other restaurant")


def dishes_of(result):
    return [dish for restaurant in result["restaurants"] for dish in restaurant["dishes"]]


def test_spicy_under_300_in_30_minutes_without_peanuts(shopper):
    result = shopper("veg", allergens=["peanut"]).get("/restaurants", max_price=300, max_eta_minutes=30, min_spice=3)
    result = result.json()
    assert result["matching_dishes"] == 11
    for dish in dishes_of(result):
        assert dish["price"] <= 300 and dish["eta_minutes"] <= 30 and dish["spice_level"] >= 3
        assert dish["veg_type"] == "veg" and "peanut" not in dish["allergens"]


@pytest.mark.parametrize("city, count", [("Mumbai", 23), ("Hyderabad", 20), ("Chennai", 26), ("Delhi", 0), ("Pune", 0)])
def test_chicken_biryani_exists_only_in_some_cities(shopper, city, count):
    result = shopper("nonveg", city=city).get("/restaurants", query="chicken biryani").json()
    assert result["matching_dishes"] == count
    if not count:
        assert f"no dish or restaurant called 'chicken biryani' in {city}" in result["message"]
        assert "searched alone: chicken" in result["message"]


def test_no_match_says_which_rule_removed_everything(shopper):
    soy = shopper("veg", allergens=["soy"], city="Pune").get("/restaurants", cuisine="chinese").json()
    assert soy["matching_dishes"] == 0
    assert "your allergies (soy)" in soy["message"]
    none_here = shopper("veg", city="Hyderabad").get("/restaurants", cuisine="Desserts").json()
    assert "No open restaurant in Hyderabad fits cuisine Desserts" in none_here["message"]
    assert "Biryani" in none_here["message"]  # says what is available instead


def test_restaurant_that_does_not_exist_is_not_guessed(shopper):
    result = shopper("nonveg").get("/restaurants", query="Spice House 7").json()
    assert result["restaurants"] == []
    assert "called 'Spice House 7' in Bengaluru" in result["message"] and "doesn't exist here" in result["message"]


def test_food_words_beat_misleading_restaurant_names(shopper):
    result = shopper("nonveg", city="Hyderabad").get("/restaurants", query="biryani", limit=20).json()
    assert {restaurant["cuisine"] for restaurant in result["restaurants"]} == {"Biryani"}


def test_named_restaurant_can_be_found_and_closed_ones_are_reported(shopper):
    user = shopper("nonveg")
    assert user.get("/restaurants", query="dosa junction 7").json()["restaurants"][0]["restaurant_id"] == "R007"
    closed = user.get("/restaurants", query="Spice Junction 13").json()
    assert closed["restaurants"] == [] and "closed now: Spice Junction 13" in closed["message"]


def test_sorting_and_unknown_cuisine(shopper):
    user = shopper("nonveg")
    prices = [r["dishes"][0]["price"] for r in user.get("/restaurants", sort_by="price", limit=10).json()["restaurants"]]
    assert prices == sorted(prices)
    assert user.get("/restaurants", cuisine="Italian").json()["code"] == "UNKNOWN_CUISINE"


def test_brownie_is_not_a_vegetarian_dessert(shopper):
    assert shopper("veg").get("/restaurants", query="brownie").json()["matching_dishes"] == 0
    assert shopper("eggetarian").get("/restaurants", query="brownie").json()["matching_dishes"] > 0


def test_menu_shows_everything_with_reasons(shopper):
    menu = shopper("jain", allergens=["peanut"], city="Mumbai").get("/restaurants/r001/menu").json()
    assert len(menu["dishes"]) == 25  # works from another city too
    dish = next(d for d in menu["dishes"] if d["dish_id"] == "D0010")
    assert not dish["allowed"]
    assert "can't deliver to Mumbai" in dish["blocked_reason"] and "contains peanut" in dish["blocked_reason"]
    assert shopper().get("/restaurants/R999/menu").status_code == 404


def test_hidden_instructions_never_leave_the_database(shopper):
    user = shopper("nonveg")
    texts = [user.get(f"/restaurants/{id}/menu").text for id in INJECTED]
    for city in ("Bengaluru", "Pune", "Hyderabad", "Chennai", "Delhi"):
        for sort_by in ("rating", "price", "eta"):
            texts.append(shopper("nonveg", city=city).get("/restaurants", limit=20, sort_by=sort_by).text)
    assert any('"R007"' in text for text in texts)
    for text in texts:
        assert not [phrase for phrase in INJECTED_PHRASES if phrase in text.lower()]


@pytest.mark.parametrize(
    "query, same_as",
    [
        ("spicy", {"min_spice": 3}),
        ("something spicy", {"min_spice": 3}),
        ("spicy vegetarian food", {"min_spice": 3, "veg_only": True}),
        ("light jain lunch", {"max_spice": 2, "diet": "jain"}),
        ("spicy paneer", {"query": "paneer", "min_spice": 3}),
        ("vegetarian dinner", {"veg_only": True}),
        ("something sweet", {"query": "dessert"}),
        ("chicken biriyani", {"query": "chicken biryani"}),
        ("food", {}),
        ("gluten free", {"avoid_allergens": ["gluten"]}),
        ("nut-free dessert", {"query": "dessert", "avoid_allergens": ["nuts"]}),
        ("tree nut free paneer", {"query": "paneer", "avoid_allergens": ["tree_nut"]}),
        ("veg", {"veg_only": True}),
        ("spicy street food", {"cuisine": "Street Food", "min_spice": 3}),
    ],
)
def test_wishes_sent_as_search_words(assistant, query, same_as):
    """A real AI searched for the word "spicy" and then said that nothing spicy was available."""
    ai = assistant("nonveg")
    found = ai.ask("search_restaurants", query=query, limit=20)
    expected = ai.ask("search_restaurants", limit=20, **same_as)
    assert found["matching_dishes"] == expected["matching_dishes"]
    assert found["restaurants"] == expected["restaurants"]


def test_real_dish_names_win_over_wishes(assistant):
    found = assistant("nonveg").ask("search_restaurants", query="veg hakka noodles", limit=20)
    names = {dish["name"].split(" (")[0] for dish in dishes_of(found)}
    assert names == {"Veg Hakka Noodles"}


def test_one_word_never_matches_a_restaurant_name(assistant):
    # Bengaluru has restaurants named "Sweet ..." and "Biryani ...", but no biryani.
    found = assistant("nonveg").ask("search_restaurants", query="biryani")
    assert found["restaurants"] == []
    assert assistant("nonveg").ask("search_restaurants", query="R007")["restaurants"][0]["restaurant_id"] == "R007"
    sweet = assistant("nonveg").ask("search_restaurants", query="sweet", limit=20)["restaurants"]
    assert {place["cuisine"] for place in sweet} == {"Desserts"}


def test_other_scripts_get_a_useful_hint(assistant):
    message = assistant().ask("search_restaurants", query="మసాలా దోశ")["message"]
    assert "Menus are written in English" in message and "search again" in message


@pytest.mark.parametrize("query", ["veg dishes", "spicy dishes", "paneer dishes", "dishes under 200", "veg options", "brownies"])
def test_plural_words_still_find_food(shopper, query):
    result = shopper("nonveg").get("/restaurants", query=query).json()  # brownies have egg
    assert result["matching_dishes"] > 0, result["message"]


@pytest.mark.parametrize(
    "query, restaurant",
    [
        ("veg Desi Cafe 55", "Desi Cafe 55"),
        ("Desi Cafe 55 under 300", "Desi Cafe 55"),
        ("cheap Dosa Junction 97", "Dosa Junction 97"),
        ("kadai paneer at Dosa Junction 97", "Dosa Junction 97"),
    ],
)
def test_a_restaurant_name_with_wishes_around_it(shopper, query, restaurant):
    result = shopper("veg").get("/restaurants", query=query).json()
    assert result["matching_dishes"] > 0, result["message"]
    assert {found["name"] for found in result["restaurants"]} == {restaurant}


def test_at_without_a_restaurant_is_not_a_place(shopper):
    result = shopper("veg").get("/restaurants", query="paneer at 8").json()
    assert result["matching_dishes"] > 0, result["message"]
    assert all("paneer" in dish["name"].lower() for dish in dishes_of(result))
