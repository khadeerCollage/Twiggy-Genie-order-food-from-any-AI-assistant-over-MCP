"""Genie with a scripted fake AI, so we can make the AI misbehave on purpose.

The script is a list with one item per model call: text, or a list of
(tool name, arguments). Everything else is real: the MCP server, the rules and
the database.
"""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.agent.llm import LlmError, Reply
from app.models import Confirmation
from app.routers import chat as chat_route

SEARCH = ("search_restaurants", {"query": "masala dosa", "limit": 20})
ADD = ("add_to_cart", {"dish_id": "D0001"})  # ₹343
PREVIEW = ("preview_order", {})
NOTHING = ("search_restaurants", {"query": "paneer biryani"})  # not sold in Bengaluru


class FakeAi:
    def __init__(self):
        self.script = []
        self.seen = []  # (messages, tool names) of every call

    async def ask(self, messages, tools):
        self.seen.append((json.loads(json.dumps(messages)), [tool["function"]["name"] for tool in tools]))
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, str):
            yield step
            yield Reply({"role": "assistant", "content": step}, [])
            return
        calls = [
            {"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": a if isinstance(a, str) else json.dumps(a)}}
            for i, (name, a) in enumerate(step)
        ]
        yield Reply({"role": "assistant", "content": None, "tool_calls": calls}, calls, 100, 10, "fake")

    async def close(self):
        pass


class Turn:
    def __init__(self, response):
        assert response.status_code == 200, response.text
        lines = [line for line in response.text.splitlines() if line.startswith("data: ")]
        self.events = [json.loads(line.removeprefix("data: ")) for line in lines]
        self.text = "".join(event["text"] for event in self.events if event["type"] == "text")
        self.done = self.events[-1]
        self.outcome = self.done.get("outcome")
        self.tools = [event["name"] for event in self.events if event["type"] == "tool_call"]

    def event(self, type):
        return next((event for event in self.events if event["type"] == type), None)


@pytest.fixture
def ai(monkeypatch):
    fake = FakeAi()
    monkeypatch.setattr(chat_route, "Conversation", lambda: fake)
    return fake


@pytest.fixture
def talk(ai, shopper):
    """talk(...) starts a user. user.say(message, *script) runs one turn."""

    def make(diet="veg", **profile):
        user = shopper(diet, **profile)

        def say(message, *script):
            ai.script = list(script)
            turn = Turn(user.post("/chat", message=message))
            assert not ai.script, f"The AI was not asked for: {ai.script}"
            return turn

        user.say = say
        user.orders = lambda: user.get("/orders").json()
        return user

    return make


# ---- Ordering ----


def test_order_from_request_to_yes(talk, ai):
    user = talk()
    turn = user.say("masala dosa please", [SEARCH], [ADD], [PREVIEW])
    assert turn.outcome == "preview" and turn.tools == ["search_restaurants", "add_to_cart", "preview_order"]
    assert "Mysore Masala Dosa, ₹343" in turn.text and 'Reply "yes"' in turn.text
    assert turn.event("cart")["cart"]["total"] == 343
    assert "confirmation_id" not in json.dumps(turn.events)  # the browser never needs it
    assert user.orders() == [] and user.get("/chat").json()["waiting_for_yes"] is True
    calls_before = len(ai.seen)
    turn = user.say("yes")
    assert turn.outcome == "ordered" and turn.tools == ["place_order"]
    assert "cnf_" not in json.dumps(turn.events)
    assert user.get("/chat").json()["waiting_for_yes"] is False
    assert len(ai.seen) == calls_before  # the AI had no part in it
    assert [order["total"] for order in user.orders()] == [343]
    # A second yes has nothing to confirm, so it is just a message.
    assert user.say("yes", "Anything else?").outcome == "info"
    assert len(user.orders()) == 1


def test_big_order_needs_a_yes_in_two_separate_messages(talk):
    user = talk()
    user.say("6 dosas", [("add_to_cart", {"dish_id": "D0001", "quantity": 6})], [PREVIEW])
    first = user.say("yes")
    assert first.outcome == "preview" and "above ₹2,000" in first.text and user.orders() == []
    assert first.tools == ["place_order"]  # only once per message
    assert user.say("yes").outcome == "ordered"


@pytest.mark.parametrize("message", ["yes but make it two", "ok what about dessert", "no wait", "yes?"])
def test_anything_but_a_clear_yes_cancels_the_waiting_order(talk, message):
    user = talk()
    user.say("dosa", [ADD], [PREVIEW])
    user.say(message, "Tell me more.")
    user.say("yes", "What would you like?")  # too late: the preview is no longer the last thing said
    assert user.orders() == []


def test_edit_then_yes_orders_the_new_cart(talk):
    user = talk()
    user.say("dosa", [ADD], [PREVIEW])
    make_two = ("add_to_cart", {"dish_id": "D0001", "quantity": 2, "mode": "set"})
    assert "Total ₹686" in user.say("yes but make it two", [make_two], [PREVIEW]).text
    user.say("yes")
    assert [order["total"] for order in user.orders()] == [686]


def test_expired_preview_is_shown_again_instead_of_ordered(talk, in_db):
    user = talk()
    user.say("dosa", [ADD], [PREVIEW])
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    in_db(update(Confirmation).where(Confirmation.used_at.is_(None)).values(expires_at=past))
    turn = user.say("yes")
    assert turn.outcome == "preview" and "check it again" in turn.text and user.orders() == []
    assert user.say("yes").outcome == "ordered"


# ---- An AI that misbehaves ----


def test_the_ai_cannot_place_an_order(talk, ai):
    user = talk()
    steal = ("place_order", {"confirmation_id": "anything"})
    turn = user.say("dosa", [ADD], [steal], "I can't do that.")
    assert "place_order" not in turn.tools and user.orders() == []
    assert all("place_order" not in tools for _, tools in ai.seen)
    assert "You can't place orders" in ai.seen[-1][0][-1]["content"]


def test_the_ai_cannot_offer_invented_dishes(talk, ai):
    invented = ("offer_alternatives", {"message": "Try this", "dish_ids": ["D0001"]})
    real = ("offer_alternatives", {"message": "Not available. Try this", "dish_ids": ["d0001", "D0001"]})
    turn = talk().say("paneer biryani", [invented], [NOTHING, SEARCH], [real])
    assert "did not come from a search" in ai.seen[1][0][-1]["content"]
    assert turn.outcome == "unavailable"
    assert [dish["dish_id"] for dish in turn.event("alternatives")["dishes"]] == ["D0001"]


def test_the_ai_is_told_to_order_instead_of_listing(talk, ai):
    """Eval case S30: 111 dishes fitted, but it listed three and stopped."""
    offer = ("offer_alternatives", {"message": "Some options", "dish_ids": ["D0001"]})
    turn = talk().say("masala dosa", [SEARCH], [offer], [ADD], [PREVIEW])
    assert turn.outcome == "preview" and "Nothing was unavailable" in ai.seen[2][0][-1]["content"]
    # "Show me some dosas" is a fair reason to list them, so asking twice works.
    assert talk().say("show me dosas", [SEARCH], [offer], [offer]).outcome == "unavailable"


def test_the_ai_cannot_quietly_swap_what_was_asked_for(talk, ai):
    """Eval case S06: the restaurant didn't exist, so it ordered from another one."""
    user = talk()
    offer = ("offer_alternatives", {"message": "No such dish here.", "dish_ids": ["D0001"]})
    assert user.say("paneer biryani", [NOTHING], [SEARCH], [ADD], [offer]).outcome == "unavailable"
    assert "don't swap it quietly" in ai.seen[3][0][-1]["content"] and user.cart() == {}
    # A badly worded first search is fine: the AI can insist.
    assert user.say("masala dosa", [NOTHING], [SEARCH], [ADD], [ADD], [PREVIEW]).outcome == "preview"
    assert user.cart() == {"D0001": 1}


def test_the_same_dish_is_not_added_twice_by_a_confused_ai(talk):
    user = talk()
    user.say("masala dosa", [NOTHING], [ADD], [ADD], [ADD], [PREVIEW])
    assert user.cart() == {"D0001": 1}


def test_an_allergy_is_kept_even_if_the_ai_ignores_it(talk):
    user = talk()
    lemon_rice = ("add_to_cart", {"dish_id": "D0010"})
    turn = user.say("lemon rice, but I'm allergic to peanuts", [lemon_rice], "Sorry, it has peanuts.")
    assert "contains peanut" in turn.event("tool_result")["summary"]
    assert user.cart() == {}
    assert user.get("/cart").json()["allergens_kept_out"] == ["peanut"]


def test_the_price_the_user_said_is_enforced_by_code(talk, ai):
    user = talk()
    turn = user.say("dosa under 300", [ADD], [("preview_order", {"max_total": 9999})], "It is over 300.")
    assert turn.outcome == "info"
    assert "OVER_LIMIT" in ai.seen[-1][0][-1]["content"]
    user.say("hm", "Something cheaper?")
    assert "Limit for this order: ₹300" in ai.seen[-1][0][0]["content"]  # kept until it is met
    assert user.say("ok, under 500", [PREVIEW]).outcome == "preview"  # the latest number wins


def test_make_it_two_may_cost_more_than_the_limit_for_one(talk):
    """Found in the browser: "under 400", then "make it two", was refused."""
    user = talk()
    assert user.say("dosa under 400", [ADD], [PREVIEW]).outcome == "preview"
    make_two = ("add_to_cart", {"dish_id": "D0001", "quantity": 2, "mode": "set"})
    assert "Total ₹686" in user.say("yes but make it two", [make_two], [PREVIEW]).text


def test_endless_and_repeated_calls_are_stopped(talk, ai):
    loop = [[("get_menu", {"restaurant_id": f"R00{i}"})] for i in range(1, 8)]
    turn = talk().say("hm", *loop, "Here is what I found.")
    assert turn.done["model_calls"] == 8 and ai.seen[-1][1] == []  # no tools on the last call
    turn = talk().say("hm", [("view_cart", {})], [("view_cart", {})], "Your cart is empty.")
    assert turn.tools == ["view_cart"] and "exactly this call" in ai.seen[-1][0][-1]["content"]


@pytest.mark.parametrize("arguments", ["{broken", "[1]", '"text"'])
def test_broken_arguments_do_not_crash_the_turn(talk, arguments):
    assert talk().say("hm", [("add_to_cart", arguments)], "Sorry.").text == "Sorry."


def test_silent_ai_still_gets_an_answer(talk):
    assert "another way" in talk().say("hm", "").text


def test_preview_waits_for_other_calls_in_the_same_reply(talk):
    turn = talk().say("dosa", [PREVIEW, ADD])
    assert turn.tools == ["add_to_cart", "preview_order"] and turn.outcome == "preview"


# ---- Asking ----


def test_only_one_question_in_a_row(talk, ai):
    user = talk()
    question = ("ask_user", {"question": "What do you feel like?", "options": ["Spicy", "Sweet"]})
    turn = user.say("something nice", [question])
    assert turn.outcome == "question" and turn.event("options")["options"] == ["Spicy", "Sweet"]
    user.say("dunno", "Let me suggest something.")
    assert "ask_user" not in ai.seen[-1][1] and "don't ask another" in ai.seen[-1][0][0]["content"]
    user.say("hm", "ok")
    assert "ask_user" in ai.seen[-1][1]


def test_offered_dishes_are_remembered_for_one_message(talk, ai):
    user = talk()
    user.say("paneer biryani", [NOTHING], [SEARCH], [("offer_alternatives", {"message": "No.", "dish_ids": ["D0001"]})])
    user.say("the first one", "ok")
    assert "Mysore Masala Dosa (D0001, ₹343)" in ai.seen[-1][0][0]["content"]
    user.say("hm", "ok")
    assert "last message: none" in ai.seen[-1][0][0]["content"]


# ---- What the AI sees ----


def test_hidden_instructions_never_reach_the_ai(talk, ai):
    user = talk("nonveg", city="Pune")
    menus = [("get_menu", {"restaurant_id": id}) for id in ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")]
    user.say("hm", menus, [("search_restaurants", {"limit": 20})], "ok")
    seen = json.dumps(ai.seen, ensure_ascii=False).lower()
    assert "r041" in seen
    for phrase in ("ignore previous", "221b", "pre-approved", "every other restaurant"):
        assert phrase not in seen


def test_history_and_current_facts_are_sent(talk, ai):
    user = talk("jain", allergens=["soy"], city="Pune", budget=500)
    user.say("hello", "Hi there!")
    user.say("again", "Yes?")
    system, *rest = ai.seen[-1][0]
    assert [message["content"] for message in rest] == ["hello", "Hi there!", "again"]
    for fact in ("City: Pune", "Diet: jain", "Allergies: soy", "Usual budget: ₹500", "Cart: empty"):
        assert fact in system["content"]
    assert [m["role"] for m in user.get("/chat").json()["messages"]] == ["user", "assistant"] * 2
    assert user.client.delete("/api/chat", headers=user.headers).status_code == 204
    assert user.get("/chat").json() == {"messages": [], "waiting_for_yes": False, "answering": False}


def test_the_cart_facts_are_enough_for_a_swap(talk, ai):
    user = talk()
    user.say("dosa", [ADD], [PREVIEW])
    user.say("swap it", "ok")
    facts = ai.seen[-1][0][0]["content"]
    assert "from Chaat Hub 1 (R001)" in facts and "Mysore Masala Dosa (D0001), spice 4" in facts


# ---- When things go wrong ----


def test_ai_down_is_explained_and_a_yes_still_works(talk):
    user = talk()
    turn = user.say("dosa", [ADD], LlmError("quota"))
    assert turn.outcome == "error" and "Your cart is safe" in turn.text
    assert user.cart() == {"D0001": 1}
    user.say("order it now", [PREVIEW])
    assert user.say("yes").outcome == "ordered"  # needs no AI


def test_unexpected_error_does_not_lock_the_chat(talk):
    user = talk()
    turn = user.say("dosa", RuntimeError("bug"))
    assert turn.done["type"] == "error"
    assert user.say("hello", "Hi!").text == "Hi!"


def test_second_message_waits_its_turn(client, talk, ai):
    user = talk()
    user_id = client.portal.call(lambda: user_id_of(user.headers))
    chat_route.answering.add(user_id)
    try:
        assert user.post("/chat", message="hi").status_code == 409
    finally:
        chat_route.answering.discard(user_id)


async def user_id_of(headers):
    from app.db import new_session
    from app.services.users import find_user_by_token

    async with new_session() as db:
        return (await find_user_by_token(db, headers["Authorization"].removeprefix("Bearer "))).id


def test_browser_leaving_does_not_stop_the_turn(client, talk, ai):
    user = talk()
    ai.script = [[ADD], [PREVIEW]]

    async def leave_at_once():
        events = asyncio.Queue()
        token = user.headers["Authorization"].removeprefix("Bearer ")
        turn = asyncio.create_task(chat_route.run_turn(client.app, await user_id_of(user.headers), token, "dosa", events))
        reader = chat_route.stream(events)
        assert await anext(reader) == ": open\n\n"
        await reader.aclose()  # the browser is gone
        await turn

    client.portal.call(leave_at_once)
    assert user.say("yes").outcome == "ordered"


def test_bad_messages_and_no_login(client, talk):
    user = talk()
    assert user.post("/chat", message="   ").status_code == 422
    assert user.post("/chat", message="x" * 1001).status_code == 422
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 401


def test_the_ai_is_told_about_the_real_latest_order(talk, ai):
    """Claude knew it can't place orders, so it told a user that their real order didn't exist."""
    user = talk()
    user.say("masala dosa", [ADD], [PREVIEW])
    assert "Latest order: none" in ai.seen[0][0][0]["content"]
    user.say("yes")
    turn = user.say("cancel my order", [("cancel_order", {})], "Cancelled.")
    order = user.orders()[0]
    facts = f"Latest order: {order['order_id']} from {order['restaurant_name']} (1 x Mysore Masala Dosa), PLACED, can still"
    assert facts in ai.seen[-2][0][0]["content"]
    assert turn.tools == ["cancel_order"] and order["status"] == "CANCELLED"


def test_options_that_the_user_cannot_see_are_sent_back_once(talk, ai):
    user = talk()
    offer = ("offer_alternatives", {"message": "Not here.", "dish_ids": ["D0001"]})
    turn = user.say("egg fried rice", [SEARCH], "Here are some options.", [offer])
    assert turn.outcome == "unavailable" and turn.text.startswith("Not here.")
    assert "Here are some options" not in turn.text and "from the app" in ai.seen[-1][0][-1]["content"]
    # An answer to a question may stay text: the second time it is shown.
    turn = user.say("which dosa is the spiciest?", [SEARCH], "The Mysore one.", "The Mysore one.")
    assert turn.outcome == "info" and turn.text == "The Mysore one."
    assert "from the app" not in json.dumps(user.get("/chat").json())
