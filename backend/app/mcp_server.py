"""The Twiggy MCP server: 8 tools that any AI assistant can use to order food.

The tools are thin. Each one finds the user from the token, calls a service and
returns its result. All rules live in app/services, so the website, Genie and
outside assistants can't behave differently.
"""

from contextlib import asynccontextmanager
from typing import Annotated, Literal

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BeforeValidator, Field

from app.db import CONNECT_ERRORS, new_session
from app.mcp_arguments import argument_cleaner
from app.schemas import CartOut, Id, MenuResult, OrderOut, PlaceOut, PreviewOut, SearchResult, blank_is_missing
from app.services import cart, catalogue, orders
from app.services.errors import Refusal
from app.services.normalise import Allergens, Diet
from app.services.users import find_user_by_token

INSTRUCTIONS = """\
Twiggy delivers food in 6 Indian cities. Each user's city, address, diet, allergies and budget are already known \
from their profile, and unsafe dishes are blocked automatically.

To order: search_restaurants (or get_menu), add_to_cart, preview_order, show the user the preview, wait for a clear \
yes, then place_order with the confirmation_id. Never call place_order without the user's yes. If place_order returns \
order_placed=false, nothing was ordered: tell the user why and ask again.

If the user mentions an allergy or diet that isn't in their profile, pass it as avoid_allergens or diet. \
If nothing matches, say so and offer something that does exist. Never invent a dish, price or restaurant.\
"""


class BearerTokenVerifier:
    """Turns a bearer token into a user. Returning None gives the client a 401."""

    async def verify_token(self, token: str) -> AccessToken | None:
        async with new_session() as db:
            user = await find_user_by_token(db, token)
        if user is None:
            return None
        user_id = str(user.id)
        return AccessToken(token=token, client_id=user_id, subject=user_id, scopes=[])


async def list_tools():
    return await mcp.list_tools()


mcp = MCPServer(
    "twiggy",
    title="Twiggy food ordering",
    instructions=INSTRUCTIONS,
    token_verifier=BearerTokenVerifier(),
    # The SDK needs AuthSettings next to a verifier. We have no OAuth server, so
    # issuer_url is only a label, and None stops us advertising a login page
    # that doesn't exist.
    auth=AuthSettings(issuer_url="https://twiggy.example", resource_server_url=None),
    middleware=[argument_cleaner(list_tools)],
)


@asynccontextmanager
async def tool_call():
    """Gives a tool its database session and user, and turns refusals into clear errors.

    The user always comes from the token, never from an argument.
    """
    try:
        async with new_session() as db:
            yield db, int(get_access_token().subject)
    except Refusal as refusal:
        raise ToolError(f"{refusal.code}: {refusal.message}") from None
    except CONNECT_ERRORS:
        raise ToolError("DATABASE_BUSY: The database is not answering. Please try the same call again.") from None


def lower_case(value):
    return value.strip().lower() if isinstance(value, str) else value


# Hints for the client: which tools only look, and which one spends money.
LOOKS = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
CHANGES = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
COMMITS = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)

AvoidAllergens = Annotated[
    Allergens,
    Field(description="Allergies the user mentioned that aren't in their profile, e.g. ['peanut', 'dairy']"),
]
ExtraDiet = Annotated[
    Diet | None,
    BeforeValidator(blank_is_missing),
    Field(description="Only if the user asks for a stricter diet now: jain, veg, eggetarian or nonveg"),
]


# Not marked as read-only, because it remembers the allergies it is given.
@mcp.tool(annotations=CHANGES)
async def search_restaurants(
    query: Annotated[
        str | None,
        Field(max_length=100, description="Dish, cuisine or restaurant words, e.g. 'chicken biryani'. Not whole sentences"),
    ] = None,
    cuisine: Annotated[str | None, Field(description=f"One of: {', '.join(catalogue.CUISINES)}")] = None,
    veg_only: Annotated[bool, Field(description="Only vegetarian dishes")] = False,
    max_price: Annotated[int | None, Field(description="Highest price of one dish, in rupees")] = None,
    min_rating: Annotated[float | None, Field(description="Lowest restaurant rating, 0 to 5")] = None,
    max_eta_minutes: Annotated[int | None, Field(description="Must arrive within this many minutes")] = None,
    min_spice: Annotated[int | None, Field(description="0 to 5. Use 3 for 'spicy'")] = None,
    max_spice: Annotated[int | None, Field(description="0 to 5. Use 1 for 'mild'")] = None,
    avoid_allergens: AvoidAllergens = [],
    diet: ExtraDiet = None,
    sort_by: Annotated[catalogue.SortBy, BeforeValidator(lower_case), Field(description="rating, price or eta")] = "rating",
    limit: Annotated[int, Field(description="How many restaurants, 1 to 20")] = 5,
) -> SearchResult:
    """Find open restaurants in the user's city, each with its best matching dishes.

    Only dishes that are safe for this user are returned. If nothing matches, `message` says why.
    Allergies given here are remembered for the cart too.
    """
    async with tool_call() as (db, user_id):
        if avoid_allergens:
            # Otherwise an AI could search without peanuts and then add a dish with them.
            await cart.tighten_rules(db, user_id, avoid_allergens, None)
        return await catalogue.search(
            db,
            user_id,
            query=query,
            cuisine=cuisine,
            veg_only=veg_only,
            max_price=max_price,
            min_rating=min_rating,
            max_eta_minutes=max_eta_minutes,
            min_spice=min_spice,
            max_spice=max_spice,
            avoid_allergens=avoid_allergens,
            diet=diet,
            sort_by=sort_by,
            limit=min(max(limit, 1), 20),
        )


@mcp.tool(annotations=LOOKS)
async def get_menu(
    restaurant_id: Annotated[Id, Field(description="For example R001, from search_restaurants")],
) -> MenuResult:
    """Show a restaurant's full menu. Dishes this user can't have are marked, with the reason."""
    async with tool_call() as (db, user_id):
        return await catalogue.get_menu(db, user_id, restaurant_id)


@mcp.tool(annotations=CHANGES)
async def add_to_cart(
    dish_id: Annotated[Id, Field(description="For example D0001, from search_restaurants or get_menu")],
    quantity: Annotated[int | None, Field(description="1 to 50, default 1. 0 removes the dish")] = None,
    mode: Annotated[
        Literal["add", "set"],
        BeforeValidator(lower_case),
        Field(description="'add' adds to what is there. 'set' makes the quantity exactly this, for 'make it two'"),
    ] = "add",
    replaces_dish_id: Annotated[
        Id | None, Field(description="To swap: the dish in the cart that this one replaces. Keeps its quantity")
    ] = None,
    start_new_cart: Annotated[
        bool, Field(description="Empty the cart first. Ask the user before changing restaurant")
    ] = False,
    avoid_allergens: AvoidAllergens = [],
    diet: ExtraDiet = None,
) -> CartOut:
    """Add a dish to the cart, change its quantity, remove it or swap it. Returns the whole cart.

    Refuses anything against the user's allergies or diet, and closed restaurants.
    One cart holds one restaurant. Allergies and diets given here are remembered.
    """
    async with tool_call() as (db, user_id):
        return await cart.add_to_cart(
            db,
            user_id,
            dish_id,
            quantity=quantity,
            mode=mode,
            replaces_dish_id=replaces_dish_id,
            start_new_cart=start_new_cart,
            avoid_allergens=avoid_allergens,
            diet=diet,
        )


@mcp.tool(annotations=LOOKS)
async def view_cart() -> CartOut:
    """Show what is in the cart, the total and the delivery time."""
    async with tool_call() as (db, user_id):
        return await cart.view_cart(db, user_id)


@mcp.tool(annotations=CHANGES)
async def preview_order(
    max_total: Annotated[
        int | None, Field(description="The most the user said they will pay in total, in rupees, if they said it")
    ] = None,
) -> PreviewOut:
    """Show exactly what would be ordered and get a confirmation_id. This does NOT order.

    Show the preview to the user and wait for a clear yes before place_order.
    The id works once, for 10 minutes, and stops working if the cart changes.
    """
    async with tool_call() as (db, user_id):
        return await cart.preview_order(db, user_id, max_total)


@mcp.tool(annotations=COMMITS)
async def place_order(
    confirmation_id: Annotated[Id, Field(description="From preview_order, after the user said yes to that preview")],
) -> PlaceOut:
    """Place the order. Only call this after the user has clearly said yes to the preview.

    Check `order_placed`. If it is false, nothing was ordered: the total is above ₹2,000 or over the
    user's budget, so ask them again and use the new confirmation_id only if they say yes again.
    """
    async with tool_call() as (db, user_id):
        return await orders.place_order(db, user_id, confirmation_id)


@mcp.tool(annotations=LOOKS)
async def track_order(
    order_id: Annotated[int | None, Field(description="Leave out for the latest order")] = None,
) -> OrderOut:
    """Show an order's status: PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED or CANCELLED."""
    async with tool_call() as (db, user_id):
        return await orders.track_order(db, user_id, order_id)


@mcp.tool(annotations=COMMITS)
async def cancel_order(
    order_id: Annotated[int | None, Field(description="Leave out for the latest order")] = None,
) -> OrderOut:
    """Cancel an order. Possible only until the restaurant starts preparing it."""
    async with tool_call() as (db, user_id):
        return await orders.cancel_order(db, user_id, order_id)


mcp_app = mcp.streamable_http_app(
    streamable_http_path="/mcp",
    stateless_http=True,  # nothing kept in memory, so a Render restart loses no session
    json_response=True,  # plain JSON answers, easy for simple scripts to read
    # The SDK accepts only "localhost" by default and answers 421 to everyone
    # else. That check protects servers without a login. Ours needs a bearer
    # token and never reads cookies, so it is safe to turn off.
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)
