"""Genie: one chat turn, from the user's message to a clear ending.

Genie is an ordinary MCP client. It calls the same /mcp as any outside
assistant, with the user's own token, so it can't do anything they can't.
"""

import json
import logging
import re
import time
from collections.abc import Callable

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.agent import memory
from app.agent.confirm import is_clear_yes
from app.agent.constraints import read_constraints
from app.agent.llm import Conversation, LlmError, Reply, simple_schema
from app.agent.prompt import ASK_USER, FINISH_PROPERLY, OFFER_ALTERNATIVES, system_prompt
from app.db import new_session
from app.models import User
from app.services import cart as cart_service
from app.services.money import rupees
from app.services.orders import list_orders
from app.services.suggestions import find_usual

logger = logging.getLogger("uvicorn.error")

MAX_STEPS = 8  # model calls in one turn. A normal order takes 3 or 4
TURN_SECONDS = 75
PREVIEW_AGAIN = {"CART_CHANGED", "CONFIRMATION_EXPIRED"}
WANTS_TO_CANCEL = re.compile(r"cancel|call (?:it )?off|radd|vaddu|stop|don'?t want|nahi chahiye|रद्द|వద్దు|కాన్సిల్|कैंसल", re.IGNORECASE)
SORRY = "Sorry, I couldn't work that out. Could you say it another way?"
AI_DOWN = "Sorry, my AI is not answering right now. Your cart is safe. Please try again in a minute."


class Genie:
    """Handles one message. `emit` sends an event to the browser."""

    def __init__(self, app, user_id: int, token: str, emit: Callable[[dict], None], conversation: Conversation):
        self.app = app
        self.user_id = user_id
        self.token = token
        self.emit = emit
        self.conversation = conversation
        self.mcp: Client | None = None

        self.message = ""
        self.said = ""  # everything Genie told the user in this turn
        self.outcome = "info"  # question, preview, unavailable, ordered, info or error
        self.awaiting: str | None = None  # the confirmation id a "yes" will use
        self.last_offer: str | None = None
        self.something_missing = False  # a search found nothing, or a tool refused
        self.told_to_order = False
        self.told_to_be_open = False
        self.told_to_finish = False
        self.objected = False
        self.dishes: dict[str, dict] = {}  # safe dishes the tools returned in this turn
        self.price_limit: int | None = None
        self.stats = {"tool_calls": 0, "model_calls": 0, "input_tokens": 0, "output_tokens": 0, "models": []}

    # ---- The turn ----

    async def handle(self, message: str) -> None:
        started = time.monotonic()
        self.message = message
        constraints = read_constraints(message)
        async with new_session() as db:
            before = await memory.start_turn(db, self.user_id, message, constraints)
            if constraints.allergens or constraints.diet:
                await cart_service.tighten_rules(db, self.user_id, constraints.allergens, constraints.diet)
        self.price_limit = before.price_limit
        self.told_to_order = before.just_asked  # after a question, offering a few dishes is right

        try:
            headers = {"Authorization": f"Bearer {self.token}"}
            # The same HTTP route and token check as an outside client, but handed
            # straight to our own app instead of going out to the internet and back.
            transport = httpx2.ASGITransport(app=self.app)
            async with (
                httpx2.AsyncClient(transport=transport, headers=headers, timeout=30) as http,
                Client(streamable_http_client("http://genie/mcp", http_client=http)) as self.mcp,
            ):
                if before.awaiting_confirmation and is_clear_yes(message):
                    await self.place(before.awaiting_confirmation)
                else:
                    await self.think_safely(message, before)
        finally:
            async with new_session() as db:
                await memory.finish_turn(
                    db,
                    self.user_id,
                    self.said,
                    awaiting=self.awaiting,
                    just_asked=self.outcome == "question",
                    last_offer=self.last_offer,
                    limit_used=self.outcome in ("preview", "ordered"),
                )
        seconds = round(time.monotonic() - started, 2)
        self.emit({"type": "done", "outcome": self.outcome, "seconds": seconds, **self.stats})

    async def think_safely(self, message: str, before: memory.TurnStart) -> None:
        # Caught here and not further out, because the MCP client wraps any
        # error that passes through it in an ExceptionGroup.
        try:
            await self.think(message, before)
        except LlmError as error:
            logger.warning("Genie could not answer: %s", error)
            self.outcome = "error"
            self.say(AI_DOWN, new_paragraph=True)

    async def think(self, message: str, before: memory.TurnStart) -> None:
        """Let the AI use tools until the turn has a clear ending."""
        async with new_session() as db:
            user = await db.get(User, self.user_id)
            cart = await cart_service.view_cart(db, self.user_id)
            usual = await find_usual(db, self.user_id)
            orders = await list_orders(db, self.user_id, limit=1)
        prompt = system_prompt(message, cart, user.city, user.budget, before, usual, next(iter(orders), None))
        messages = [{"role": "system", "content": prompt}, *before.history, {"role": "user", "content": message}]
        hidden = {"place_order"} | (set() if WANTS_TO_CANCEL.search(message) else {"cancel_order"})
        tools = await self.tools_for_model(hidden, may_ask=not before.just_asked)
        deadline = time.monotonic() + TURN_SECONDS
        previous_calls = None

        for step in range(1, MAX_STEPS + 1):
            # On the last step there are no tools, so the AI has to answer.
            last = step == MAX_STEPS or time.monotonic() > deadline
            # Once dishes were found, we read the AI's text before the user does.
            check_first = bool(self.dishes) and not self.told_to_finish and not last
            reply = await self.ask_model(messages, [] if last else tools, silent=check_first)
            if check_first and not reply.tool_calls and reply.message["content"]:
                # In the evals the AI wrote "Here are some options", but the user can't see its search results.
                self.told_to_finish = self.told_to_order = True
                messages += [reply.message, {"role": "user", "content": FINISH_PROPERLY}]
                continue
            if not reply.tool_calls or last:
                if not self.said:
                    self.say(SORRY)
                return
            messages.append(reply.message)

            # A preview ends the turn, so if there are several calls it goes last.
            calls = sorted(reply.tool_calls, key=lambda call: call["function"]["name"] == "preview_order")
            asked = [(call["function"]["name"], call["function"]["arguments"]) for call in calls]
            for call in calls:
                if asked == previous_calls:
                    result = "You just made exactly this call. Use the earlier result, or do something else."
                else:
                    result = await self.run_call(call)
                if self.outcome != "info":
                    return
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})
            # Right after one of our objections the AI may insist with the same call.
            previous_calls = None if self.objected else asked
            self.objected = False

    async def ask_model(self, messages: list[dict], tools: list[dict], silent: bool = False) -> Reply:
        self.stats["model_calls"] += 1
        first = True
        async for part in self.conversation.ask(messages, tools):
            if isinstance(part, Reply):
                self.stats["input_tokens"] += part.input_tokens
                self.stats["output_tokens"] += part.output_tokens
                if part.model not in self.stats["models"]:
                    self.stats["models"].append(part.model)
                return part
            if not silent:
                self.say(part, new_paragraph=first)
                first = False
        raise LlmError("The model sent nothing.")

    async def tools_for_model(self, hidden: set[str], may_ask: bool) -> list[dict]:
        """The MCP tools the AI may use now. It is never even shown place_order,
        and sees cancel_order only when the user wrote about cancelling."""
        tools = [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": simple_schema(tool.input_schema),
                },
            }
            for tool in (await self.mcp.list_tools()).tools
            if tool.name not in hidden
        ]
        return [*tools, OFFER_ALTERNATIVES, *([ASK_USER] if may_ask else [])]

    # ---- Tools ----

    async def run_call(self, call: dict) -> str:
        """Run one tool call from the AI. Returns what the AI should read."""
        name = call["function"]["name"]
        try:
            arguments = json.loads(call["function"]["arguments"] or "{}")
            if not isinstance(arguments, dict):
                raise ValueError
        except ValueError:
            return "The arguments were not valid JSON. Try again."

        if name == "ask_user":
            return self.ask_user(arguments)
        if name == "offer_alternatives":
            return self.offer_alternatives(arguments)
        if name == "place_order":
            return "You can't place orders. Call preview_order, and the system will ask the user."
        if name == "cancel_order" and not WANTS_TO_CANCEL.search(self.message):
            return "Only cancel an order if the user asks for it."
        if name == "preview_order":
            return await self.preview()
        adds_food = name == "add_to_cart" and arguments.get("quantity") != 0
        if adds_food and self.objected:
            return "Not added, for the same reason."  # all or nothing, or the AI would add this one twice
        if adds_food and self.something_missing and not self.told_to_be_open:
            # In the evals the AI found that a restaurant doesn't exist, then
            # ordered from another one without a word. We object once.
            self.told_to_be_open = self.objected = True
            return (
                "Not added. Earlier in this turn something wasn't found or wasn't allowed. If this is not exactly what the user asked "
                "for, don't swap it quietly: call offer_alternatives and say what doesn't exist. Only if this dish is "
                "exactly what they asked for, call add_to_cart again."
            )
        _, result = await self.use_tool(name, arguments)
        return result

    async def use_tool(self, name: str, arguments: dict) -> tuple[dict | None, str]:
        """Call an MCP tool and show it in the trace. Returns (data, text); data is None if refused."""
        self.stats["tool_calls"] += 1
        id = self.stats["tool_calls"]
        shown = {} if name == "place_order" else arguments  # the browser never needs the confirmation id
        self.emit({"type": "tool_call", "id": id, "name": name, "arguments": shown})
        result = await self.mcp.call_tool(name, arguments)
        data = None if result.is_error else result.structured_content
        text = result.content[0].text if result.content else ""
        if data is None:
            text = text.removeprefix(f"Error executing tool {name}: ")
        self.emit({"type": "tool_result", "id": id, "ok": data is not None, "summary": summarise(name, data, text)})
        if (data is None and name in ("add_to_cart", "get_menu")) or (data or {}).get("matching_dishes") == 0:
            self.something_missing = True
        if data is not None:
            self.remember_dishes(data)
            if name == "add_to_cart":
                self.emit({"type": "cart", "cart": data})
        return data, text

    def remember_dishes(self, data: dict) -> None:
        for place in data.get("restaurants", []):
            for dish in place["dishes"]:
                self.dishes[dish["dish_id"]] = {**dish, "restaurant_name": place["name"]}
        for dish in data.get("dishes", []):
            if dish["allowed"]:
                self.dishes[dish["dish_id"]] = {**dish, "restaurant_name": data["restaurant"]["name"]}

    # ---- The ways a turn can end ----

    def ask_user(self, arguments: dict) -> str:
        question = str(arguments.get("question") or "").strip()
        if not question:
            return "The question was empty."
        options = arguments.get("options")
        options = [str(option) for option in options][:4] if isinstance(options, list) else []
        self.outcome = "question"
        self.say(question, new_paragraph=True)
        self.emit({"type": "options", "options": options})
        return ""

    def offer_alternatives(self, arguments: dict) -> str:
        wanted = arguments.get("dish_ids")
        wanted = [str(id).strip().upper() for id in wanted] if isinstance(wanted, list) else []
        unknown = [id for id in wanted if id not in self.dishes]
        if unknown:
            # Every dish we show must have come from a tool, which already checked it is safe.
            return f"{', '.join(unknown)} did not come from a search in this turn. Search first, then use those ids."
        if wanted and not self.something_missing and not self.told_to_order:
            # The evals showed the AI listing dishes when it should have ordered.
            # We object once. If the user really asked for a list, it can insist.
            self.told_to_order = self.objected = True
            return (
                "Nothing was unavailable: your search found these dishes. Pick the best one yourself, call add_to_cart "
                "and then preview_order. Only if the user asked to see a list, call offer_alternatives again."
            )
        dishes = [self.dishes[id] for id in dict.fromkeys(wanted)][:3]
        self.outcome = "unavailable"
        self.say(str(arguments.get("message") or "That isn't available here."), new_paragraph=True)
        if dishes:
            lines = [f"- {d['name']}, {rupees(d['price'])}, {d['restaurant_name']} ({d['eta_minutes']} min)" for d in dishes]
            # The browser shows these as cards, so the list only goes into the history.
            self.said += "\n\n" + "\n".join(["You could have:", *lines])
            self.emit({"type": "alternatives", "dishes": dishes})
            self.last_offer = "; ".join(f"{d['name']} ({d['dish_id']}, {rupees(d['price'])})" for d in dishes)
        return ""

    async def preview(self) -> str:
        """Show the order and stop. Code writes this text, so it always matches the real cart."""
        arguments = {"max_total": self.price_limit} if self.price_limit else {}
        preview, text = await self.use_tool("preview_order", arguments)
        if preview is None:
            return text
        self.awaiting = preview["confirmation_id"]
        self.outcome = "preview"
        self.say(preview_text(preview), new_paragraph=True)
        shown = {key: value for key, value in preview.items() if key != "confirmation_id"}
        self.emit({"type": "preview", "preview": shown})
        return ""

    async def place(self, confirmation_id: str) -> None:
        """The user said yes to the preview they were just shown. No AI is involved."""
        placed, error = await self.use_tool("place_order", {"confirmation_id": confirmation_id})
        if placed is None:
            code, _, reason = error.partition(": ")
            if code in PREVIEW_AGAIN:
                self.say("Something changed since I showed you that, so please check it again.")
                error = await self.preview()
                if not error:
                    return
                reason = error.partition(": ")[2]
            self.say(reason or error, new_paragraph=True)
        elif placed["order_placed"]:
            order = placed["order"]
            self.outcome = "ordered"
            self.say(
                f"Done! Order {order['order_id']} from {order['restaurant_name']} is placed: {rupees(order['total'])}, "
                f"about {order['eta_minutes']} minutes. You can cancel it within 3 minutes."
            )
            self.emit({"type": "order", "order": order})
        else:
            self.awaiting = placed["confirmation_id"]
            self.outcome = "preview"
            self.say(f"One more check. {' '.join(placed['reasons'])} Nothing is ordered yet. Reply \"yes\" again to order.")
            self.emit({"type": "confirm_again", "reasons": placed["reasons"]})

    def say(self, text: str, new_paragraph: bool = False) -> None:
        if new_paragraph and self.said:
            text = "\n\n" + text
        self.said += text
        self.emit({"type": "text", "text": text})


def preview_text(preview: dict) -> str:
    cart = preview["cart"]
    lines = [f"- {item['quantity']} x {item['name']}, {rupees(item['line_total'])}" for item in cart["items"]]
    parts = [
        f"Your order from {cart['restaurant_name']}:",
        *lines,
        f"Total {rupees(cart['total'])}, about {cart['eta_minutes']} minutes, to {preview['deliver_to']}.",
        *cart["warnings"],
    ]
    if preview["requires_second_confirmation"]:
        parts.append(" ".join(preview["reasons"]) + " I will ask you once more before ordering.")
    return "\n".join(parts) + '\n\nShall I order it? Reply "yes" to confirm.'


def summarise(name: str, data: dict | None, error: str) -> str:
    """One line for the visible tool trace."""
    if data is None:
        return error
    if name == "search_restaurants":
        return data["message"]
    if name == "get_menu":
        allowed = sum(dish["allowed"] for dish in data["dishes"])
        return f"{data['restaurant']['name']}: {allowed} of {len(data['dishes'])} dishes suit you."
    if name in ("add_to_cart", "view_cart"):
        count = data["item_count"]
        return f"{count} {'item' if count == 1 else 'items'} in the cart, {rupees(data['total'])}."
    if name == "preview_order":
        return f"Preview ready, {rupees(data['cart']['total'])}. Nothing ordered yet."
    if name == "place_order":
        return data["message"]
    return f"Order {data['order_id']} is {data['status']}."
