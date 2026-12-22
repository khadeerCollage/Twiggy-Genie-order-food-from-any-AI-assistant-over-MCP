import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app

TOKEN = "test-token"


# One client for the whole run: the MCP session manager can start only once per process.
@pytest.fixture(scope="session")
def client():
    settings.probe_token = TOKEN
    with TestClient(app, base_url="https://twiggy.example") as test_client:
        yield test_client


@pytest.fixture
def call_tool(client):
    """Call an MCP tool the way a simple script would: one plain POST."""

    def call(name, arguments=None, token=TOKEN):
        headers = {"Accept": "application/json, text/event-stream"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
        return client.post("/mcp", json=body, headers=headers, follow_redirects=False)

    return call
