"""Check a running server from the outside, the way an examiner would.

    python -m scripts.smoke https://twiggy-genie-teal.vercel.app

It makes a new test user, connects with the official MCP client, and orders food.
"""

import asyncio
import sys
import time

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


async def main(base_url: str) -> None:
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    async with httpx2.AsyncClient(timeout=90) as http:
        response = await http.post(f"{base_url}/api/eval/token", json=profile)
        response.raise_for_status()
        no_token = await http.post(f"{base_url}/mcp", json={})
        assert no_token.status_code == 401, "without a token /mcp must answer 401"
        print("ok  test token made, and /mcp refuses calls without one")

    headers = {"Authorization": f"Bearer {response.json()['token']}"}
    async with (
        httpx2.AsyncClient(headers=headers, timeout=90) as http,
        Client(streamable_http_client(f"{base_url}/mcp", http_client=http)) as client,
    ):

        async def call(tool: str, **arguments):
            started = time.perf_counter()
            result = await client.call_tool(tool, arguments)
            seconds = time.perf_counter() - started
            answer = result.content[0].text if result.is_error else result.structured_content
            print(f"    {tool} took {seconds:.2f} s")
            return answer

        tools = {tool.name for tool in (await client.list_tools()).tools}
        assert len(tools) == 8, tools
        print("ok  8 tools listed")

        found = await call("search_restaurants", query="masala dosa", max_price=400)
        dish = found["restaurants"][0]["dishes"][0]
        print(f"ok  search found {found['matching_dishes']} dishes")

        refused = await call("add_to_cart", dish_id="D0010")
        assert "contains peanut" in refused, refused
        print("ok  a dish with the user's allergen was refused")

        await call("add_to_cart", dish_id=dish["dish_id"])
        refused = await call("place_order", confirmation_id="made-up")
        assert "INVALID_CONFIRMATION" in refused, refused
        print("ok  no order without a real confirmation id")

        preview = await call("preview_order")
        placed = await call("place_order", confirmation_id=preview["confirmation_id"])
        assert placed["order_placed"], placed
        assert (await call("cancel_order"))["status"] == "CANCELLED"
        print("ok  order placed and cancelled")
    print("All checks passed.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m scripts.smoke <address>")
    asyncio.run(main(sys.argv[1].rstrip("/")))
