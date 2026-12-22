"""Test setup. The tests need their own Postgres, never the real database.

Default: a local one on port 5544 (see the README). Every run wipes it.
"""

import os

TEST_DATABASE_URL = os.environ.get(
    "TWIGGY_TEST_DATABASE_URL", "postgresql://postgres@127.0.0.1:5544/twiggy_test?sslmode=disable"
)
# Must be set before the app is imported, so the app can't pick up Neon from .env.
os.environ["TWIGGY_DATABASE_URL"] = TEST_DATABASE_URL
# No test may call a real AI: that costs money.
for company in ("CLAUDE", "GEMINI", "OPENROUTER"):
    os.environ[f"TWIGGY_{company}_API_KEY"] = ""
os.environ["TWIGGY_CLAUDE_WORKSPACE_ID"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import get_engine, new_session  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, Dish, Restaurant  # noqa: E402
from app.routers import auth, chat, eval_token, group  # noqa: E402
from scripts.seed import load, upsert  # noqa: E402


async def reset_database() -> None:
    engine = get_engine()
    if engine.url.host not in ("127.0.0.1", "localhost") or not engine.url.database.endswith("_test"):
        raise RuntimeError("Refusing to wipe a database that isn't a local test database.")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
        await upsert(connection, Restaurant, load("restaurants"))
        await upsert(connection, Dish, load("dishes"))


# One client for the whole run: the MCP session manager can start only once per process.
@pytest.fixture(scope="session")
def client():
    with TestClient(app, base_url="https://twiggy.example") as test_client:
        test_client.portal.call(reset_database)
        yield test_client


@pytest.fixture(autouse=True)
def fresh_start(client):
    """No cookies and no rate-limit counts left over from the previous test."""
    client.cookies.clear()
    for limit in (auth.signup_limit, auth.guest_limit, auth.login_limit, auth.account_limit, eval_token.eval_limit, chat.user_limit, chat.daily_limit, group.friend_limit):
        limit.hits.clear()


@pytest.fixture
def new_token(client):
    """Make a test user the way the examiners do."""

    def make(diet="veg", **profile):
        response = client.post("/api/eval/token", json={"diet": diet, **profile})
        assert response.status_code == 200, response.text
        return response.json()["token"]

    return make


class Shopper:
    """A test user with short names for the web API."""

    def __init__(self, client, token):
        self.client = client
        self.headers = {"Authorization": f"Bearer {token}"}

    def get(self, path, **params):
        return self.client.get(f"/api{path}", params=params, headers=self.headers)

    def post(self, path, **body):
        return self.client.post(f"/api{path}", json=body, headers=self.headers)

    def add(self, dish_id, quantity=1, **options):
        return self.post("/cart/items", dish_id=dish_id, quantity=quantity, **options)

    def cart(self):
        return {item["dish_id"]: item["quantity"] for item in self.get("/cart").json()["items"]}

    def preview(self, **body):
        response = self.post("/orders/preview", **body)
        assert response.status_code == 200, response.text
        return response.json()

    def place(self, confirmation_id):
        return self.post("/orders", confirmation_id=confirmation_id)


@pytest.fixture
def shopper(client, new_token):
    def make(diet="veg", **profile):
        return Shopper(client, new_token(diet, **profile))

    return make


@pytest.fixture
def in_db(client):
    """Run one statement directly on the test database."""

    def run(statement):
        async def execute():
            async with new_session() as db:
                await db.execute(statement)
                await db.commit()

        client.portal.call(execute)

    return run


@pytest.fixture
def call_tool(client):
    """Call an MCP tool the way a simple script would: one plain POST."""

    def call(name, arguments=None, token=None):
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


class Assistant:
    """An outside AI assistant that knows nothing except the 8 tools."""

    def __init__(self, call_tool, token):
        self.call_tool = call_tool
        self.token = token

    def ask(self, tool, **arguments):
        """Returns the tool's data. A refusal comes back as {"error": text}."""
        response = self.call_tool(tool, arguments, self.token)
        assert response.status_code == 200, response.text
        result = response.json()["result"]
        if result["isError"]:
            return {"error": result["content"][0]["text"]}
        return result["structuredContent"]


@pytest.fixture
def assistant(call_tool, new_token):
    def make(diet="veg", **profile):
        return Assistant(call_tool, new_token(diet, **profile))

    return make
