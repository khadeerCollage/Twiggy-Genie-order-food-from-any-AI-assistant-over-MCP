"""How /mcp behaves as a web address: tokens, redirects, caching."""

TOOLS = {
    "search_restaurants", "get_menu", "add_to_cart", "view_cart",
    "preview_order", "place_order", "track_order", "cancel_order",
}  # fmt: skip


def rpc(client, token, method, params=None):
    headers = {"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {token}"}
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers=headers, follow_redirects=False)


def test_health_answers_get_and_head(client):
    assert client.get("/healthz").json() == {"ok": True}
    assert client.head("/healthz").status_code == 200


def test_every_response_is_marked_no_store(client, call_tool):
    for response in (client.get("/healthz"), client.get("/missing"), call_tool("view_cart")):
        assert response.headers["cache-control"] == "no-store, no-transform"


def test_a_valid_token_is_needed(call_tool):
    assert call_tool("view_cart").status_code == 401
    assert call_tool("view_cart", token="wrong").status_code == 401


def test_the_login_cookie_does_not_work_here(client, new_token):
    # Otherwise another website could make a logged-in browser call our tools.
    response = client.post("/mcp", json={}, headers={"Cookie": f"twiggy_session={new_token()}"})
    assert response.status_code == 401


# The test client's host is twiggy.example, so this also proves that a
# non-localhost address is not rejected with 421, and that /mcp does not redirect.
def test_an_older_client_can_start_and_list_exactly_the_8_tools(client, new_token):
    token = new_token()
    info = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}
    start = rpc(client, token, "initialize", info)
    assert start.status_code == 200
    assert "Never call place_order without" in start.json()["result"]["instructions"]
    tools = {tool["name"]: tool for tool in rpc(client, token, "tools/list").json()["result"]["tools"]}
    assert set(tools) == TOOLS
    for tool in tools.values():
        assert tool["description"] and tool["outputSchema"]["type"] == "object"
        for name, schema in tool["inputSchema"].get("properties", {}).items():
            assert schema.get("description"), f"{tool['name']}.{name} has no description"
    assert tools["view_cart"]["annotations"]["readOnlyHint"] is True
    assert tools["place_order"]["annotations"]["destructiveHint"] is True


def test_browser_based_clients_are_allowed_but_never_with_cookies(client):
    headers = {"Origin": "https://some-client.example", "Access-Control-Request-Method": "POST"}
    headers["Access-Control-Request-Headers"] = "authorization,content-type,mcp-protocol-version"
    reply = client.options("/mcp", headers=headers)
    assert reply.status_code == 200
    assert reply.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in reply.headers


def test_the_token_can_be_part_of_the_address(client, new_token):
    """For ChatGPT and Claude connectors, which have no box for a token."""
    token = new_token()
    headers = {"Accept": "application/json, text/event-stream"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    listed = client.post(f"/mcp/{token}", json=body, headers=headers, follow_redirects=False)
    assert listed.status_code == 200, listed.text
    assert {tool["name"] for tool in listed.json()["result"]["tools"]} == TOOLS
    assert client.post("/mcp/wrong-token", json=body, headers=headers).status_code == 401
    # The address decides: a different token in the header can't switch user.
    other = client.post("/mcp/wrong-token", json=body, headers={**headers, "Authorization": f"Bearer {token}"})
    assert other.status_code == 401


def test_a_token_in_the_address_never_reaches_the_log():
    import logging

    from app.main import HideTokens

    record = logging.LogRecord("uvicorn.access", 20, "", 0, '%s - "%s %s HTTP/%s" %d', ("1.2.3.4", "POST", "/mcp/secret", "1.1", 200), None)
    HideTokens().filter(record)
    assert "secret" not in record.getMessage() and "/mcp/<token>" in record.getMessage()
