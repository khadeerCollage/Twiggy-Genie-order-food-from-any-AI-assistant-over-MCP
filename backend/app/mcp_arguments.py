"""Clean up tool arguments before the MCP SDK sees them.

The SDK silently drops an argument it doesn't know. If a client sent
`allergy: ["peanut"]`, the allergy would vanish and the call would still succeed.
So we accept the obvious other spellings and refuse everything else out loud.
"""

import re
from dataclasses import replace

from mcp.types import CallToolResult, TextContent

# Other names people and AI models use -> our name, for every tool that has it.
OTHER_NAMES = {
    "qty": "quantity",
    "count": "quantity",
    "item_id": "dish_id",
    "allergens": "avoid_allergens",
    "allergies": "avoid_allergens",
    "allergy": "avoid_allergens",
    "exclude_allergens": "avoid_allergens",
    "q": "query",
    "search": "query",
    "dish_name": "query",
    "veg": "veg_only",
    "max_eta": "max_eta_minutes",
    "confirm_id": "confirmation_id",
}
# "id" means a different thing in each tool.
ID_MEANS = {"get_menu": "restaurant_id", "add_to_cart": "dish_id", "place_order": "confirmation_id"}
ID_MEANS |= {"track_order": "order_id", "cancel_order": "order_id"}

PROFILE_ONLY = "It comes from the user's profile and no tool can change it."
WHY_NOT = {"city": PROFILE_ONLY, "location": PROFILE_ONLY, "address": PROFILE_ONLY, "delivery_address": PROFILE_ONLY}
WHY_NOT |= {"user_id": "The user comes from the access token.", "price": "Prices are set by the restaurant."}


def snake_case(name: str) -> str:
    """dishId -> dish_id"""
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", name).lower()


def clean_arguments(tool_name: str, arguments: dict, allowed: set[str]) -> dict:
    """Rename known variants. Raises ValueError for anything we don't know."""
    cleaned = {}
    for given, value in arguments.items():
        if value is None:
            continue  # many AI clients send null for "not given"
        name = snake_case(given)
        if name not in allowed:
            name = ID_MEANS.get(tool_name, name) if name == "id" else OTHER_NAMES.get(name, name)
        if name not in allowed:
            reason = WHY_NOT.get(name, "")
            raise ValueError(f"Unknown argument '{given}'. {reason} Allowed: {', '.join(sorted(allowed)) or 'none'}.")
        if name in cleaned:
            raise ValueError(f"'{name}' was given twice, under two names. Send it once.")
        cleaned[name] = value
    return cleaned


def argument_cleaner(list_tools):
    """Make the middleware. `list_tools` tells us each tool's real arguments."""

    async def middleware(ctx, call_next):
        if ctx.method != "tools/call":
            return await call_next(ctx)
        params = dict(ctx.params or {})
        arguments = params.get("arguments") or {}
        tool = next((tool for tool in await list_tools() if tool.name == params.get("name")), None)
        if tool and isinstance(arguments, dict):
            try:
                params["arguments"] = clean_arguments(tool.name, arguments, set(tool.input_schema.get("properties", {})))
            except ValueError as error:
                return CallToolResult(is_error=True, content=[TextContent(type="text", text=str(error))])
        return await call_next(replace(ctx, params=params))

    return middleware
