"""The parts of Genie that read a message without an AI."""

import pytest

from app.agent.confirm import is_clear_yes
from app.agent.constraints import read_allergens, read_constraints, read_diet
from app.agent.prompt import reply_language
from app.services.price_words import read_price_limit, take_price_limit
from scripts.seed import load

YES = """yes|Yes!|YES please|y|yep|ok|Okay.|sure|confirm|go ahead|yes, go ahead|place the order|Yes, place the order.
yes do it|looks good|ok looks good|perfect, yes|haan|haan ji|haan kar do|theek hai|order kar do|avunu|sare|avunu, order cheyyi
हाँ|ठीक है|అవును|సరే|👍|Yes, place my order|yes, I confirm|yes please 🙏|yes…|haan kardo|let's go ahead, yes|👍🏽|go ahead please|please go ahead|place it please|looks good, place it
sounds good, go ahead|place my order please"""
NOT_YES = """no|no wait|yes but make it two|yes, no onions|ok what about dessert|yes?|ok?|don't place the order|not yet|please
yes add a naan|yes 2|make it two|cancel|yes and no|the order|thanks|good|okay cancel it|haan lekin do kar do|yes to the dosa only||is this ok|is it ok
haan do kar do|haan do|ok do kar do|ha ha|ok thanks|yes for two|yes the other one|don't go ahead|go ahead and add a naan
place it for two|looks good but no onions"""


@pytest.mark.parametrize("message", [m for line in YES.split("\n") for m in line.split("|")])
def test_clear_yes(message):
    assert is_clear_yes(message)


@pytest.mark.parametrize("message", [m for line in NOT_YES.split("\n") for m in line.split("|")])
def test_not_a_clear_yes(message):
    assert not is_clear_yes(message)


@pytest.mark.parametrize(
    "message, expected",
    [
        ("no peanuts please", ["peanut"]),
        ("without dairy", ["dairy"]),
        ("I am allergic to soy", ["soy"]),
        ("I'm allergic to peanuts, milk and eggs", ["dairy", "egg", "peanut"]),
        ("no peanuts, dairy or soy", ["dairy", "peanut", "soy"]),
        ("gluten-free please", ["gluten"]),
        ("nut and dairy free", ["dairy", "peanut", "tree_nut"]),
        ("I have a tree nut allergy", ["tree_nut"]),
        ("no tree nuts", ["tree_nut"]),
        ("allergic to fish", ["fish"]),
        ("mujhe peanuts se allergy hai", ["peanut"]),
        ("egg mat dalna", ["egg"]),
        ("allergic to paneer", ["dairy"]),
        ("I can't eat peanuts", ["peanut"]),
        ("i cannot have milk", ["dairy"]),
        ("please don't add peanuts", ["peanut"]),
        ("allergies: peanuts, soy", ["peanut", "soy"]),
        ("allergic to all nuts", ["peanut", "tree_nut"]),
        ("allergic to both peanuts and soy", ["peanut", "soy"]),
        ("I have a peanut intolerance", ["peanut"]),
        ("I'm coeliac", ["gluten"]),
        ("allergic to sesame", ["sesame"]),
        ("allergic to peanuts & milk", ["dairy", "peanut"]),
        ("I’m allergic to eggs", ["egg"]),
        ("allergic to milk products, eggs", ["dairy", "egg"]),
        ("I am not vegetarian and allergic to nuts", ["peanut", "tree_nut"]),
        # An allergy, then the dish they want:
        ("I'm allergic to nuts, egg biryani please", ["peanut", "tree_nut"]),
        ("allergic to peanuts, paneer butter masala please", ["peanut"]),
        ("no nuts, prawn curry please", ["peanut", "tree_nut"]),
        ("not allergic to milk, allergic to soy", ["soy"]),
        # Not allergies:
        ("I don't have any allergies, egg biryani please", []),
        ("I don't have any allergy to nuts", []),
        ("why is there no prawn curry?", []),
        ("no known allergies", []),
        ("egg fried rice please", []),
        ("no, egg fried rice", []),
        ("I am not allergic to peanuts", []),
        ("no allergy to nuts", []),
        ("no problem with dairy", []),
        ("no ice cream today", []),
        ("I want prawn curry", []),
        ("peanut chikki. no sugar", []),
        ("coconut free dosa", []),
    ],
)
def test_allergies(message, expected):
    assert read_allergens(message) == expected


@pytest.mark.parametrize(
    "message, expected",
    [
        ("I am vegetarian", "veg"),
        ("i'm a pure vegetarian", "veg"),
        ("get me a light jain lunch", "jain"),
        ("jain food, gluten free", "jain"),
        ("a vegetarian dinner", "veg"),
        ("I’m vegetarian, get me something", "veg"),
        ("we are vegetarians", "veg"),
        ("vegetarian please", "veg"),
        ("pure veg please", "veg"),
        ("veg biryani please", None),
        ("non-veg food please", None),
        ("non veg dinner", None),
        ("is this veg?", None),
        ("chicken biryani", None),
    ],
)
def test_diets(message, expected):
    assert read_diet(message) == expected


@pytest.mark.parametrize(
    "message, expected",
    [
        ("something spicy under 300", 300),
        ("under ₹1,200", 1200),
        ("below Rs. 250 please", 250),
        ("my budget is 400", 400),
        ("under 1k", 1000),
        ("300 ke andar", 300),
        ("200 rupaye se kam", 200),
        ("under 300, no, under 500", 500),
        ("under 300 that arrives in 30 minutes", 300),
        ("increase my limit to 400", 400),
        ("my limit is 400", 400),
        ("ok make it 400", 400),
        ("fine, 343 is ok", 343),
        ("i don't want to spend more than 400", 400),
        ("not over 400", 400),
        ("never above 400", 400),
        ("400 or under", 400),
        ("cheaper than 400", 400),
        ("i want to spend more than 400", None),
        ("not over 30 minutes", None),
        ("make it 2", None),
        ("arrives in under 30 minutes", None),
        ("within 100 minutes", None),
        ("under 300 calories", None),
        ("under 300 each", None),
        ("under 5", None),
        ("order 10 paneer biryanis", None),
        ("max 4 stars", None),
    ],
)
def test_price_limits(message, expected):
    assert read_price_limit(message) == expected


def test_removing_the_limit():
    assert read_constraints("ok no limit then").removes_price_limit
    for message in ("ignore the limit", "remove the limit", "ok get me the dosa anyway"):
        assert read_constraints(message).removes_price_limit, message
    assert take_price_limit("a dessert under 150 please") == ("a dessert please", 150)
    assert not read_constraints("no limit? under 400").removes_price_limit


def test_the_40_sample_intents():
    """For every sample request, the code alone must find the stated allergy and price."""
    for intent in load("intents"):
        found = read_constraints(intent["text"])
        assert found.price_limit == intent["expect"].get("max_total"), intent["text"]
        # Never something the user didn't say.
        assert set(found.allergens) <= set(intent["profile"]["allergens"]), intent["text"]
        if "allergic" in intent["text"] or "no peanut" in intent["text"]:
            assert found.allergens == intent["profile"]["allergens"]


@pytest.mark.parametrize(
    "message, language",
    [
        ("order 10 paneer biryanis for the office", "English"),
        ("do it", "English"),
        ("bhai do chicken biryani chahiye", "Hinglish"),
        ("kuch meetha", "Hinglish"),
        ("मुझे डोसा चाहिए", "Hindi"),
        ("నాకు దోశ కావాలి", "Telugu"),
    ],
)
def test_reply_language(message, language):
    assert reply_language(message) == language
