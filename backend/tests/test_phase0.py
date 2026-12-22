def test_health_answers_get_and_head(client):
    assert client.get("/healthz").json() == {"ok": True}
    assert client.head("/healthz").status_code == 200


def test_every_response_is_marked_no_store(client, call_tool):
    for response in (client.get("/healthz"), client.get("/missing"), call_tool("whoami")):
        assert response.headers["cache-control"] == "no-store, no-transform"


def test_mcp_needs_a_valid_token(call_tool):
    assert call_tool("whoami", token=None).status_code == 401
    assert call_tool("whoami", token="wrong").status_code == 401


def test_mcp_ignores_cookies(client):
    response = client.post("/mcp", json={}, headers={"Cookie": "twiggy_probe=works"})
    assert response.status_code == 401


# The test client's host is twiggy.example, so this also proves that a
# non-localhost address is not rejected with 421, and that /mcp does not redirect.
def test_mcp_tool_returns_typed_result(call_tool):
    response = call_tool("whoami")
    assert response.status_code == 200
    assert response.json()["result"]["structuredContent"] == {"user": "probe"}


def test_mcp_rejects_unknown_arguments(call_tool):
    result = call_tool("whoami", {"allergies": ["peanut"]}).json()["result"]
    assert result["isError"] is True
    assert "allergies" in result["content"][0]["text"]


def test_empty_probe_token_lets_nobody_in(call_tool, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "probe_token", "")
    assert call_tool("whoami").status_code == 401


def test_cookie_round_trip(client):
    client.post("/api/probe/cookie")
    assert client.get("/api/probe/echo").json()["cookie_arrived"] is True
