"""Sign up, login, profile, tokens, and keeping users apart."""

import asyncio
from datetime import datetime, timezone

import pytest
from sqlalchemy import select, update

from app.db import new_session
from app.models import Cart, Token, User
from app.services.security import hash_token

PERSON = {
    "email": "Asha@Example.com",
    "password": "correct horse",
    "name": "Asha",
    "address": "12 MG Road",
    "city": "bangalore",
    "diet": "Vegetarian",
    "allergens": ["peanuts"],
    "budget": 500,
}


def sign_up(client, email):
    response = client.post("/api/auth/signup", json={**PERSON, "email": email})
    assert response.status_code == 201, response.text
    return response


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def in_database(client, query):
    async def fetch():
        async with new_session() as db:
            return (await db.scalars(query)).all()

    return client.portal.call(fetch)


def test_sign_up_logs_you_in_and_cleans_the_input(client):
    response = sign_up(client, "Asha@Example.com")
    profile = client.get("/api/profile").json()
    assert profile == response.json()
    assert profile["email"] == "asha@example.com"
    assert (profile["city"], profile["diet"], profile["allergens"]) == ("Bengaluru", "veg", ["peanut"])
    assert "password" not in response.text


def test_session_cookie_is_locked_down(client):
    cookie = sign_up(client, "cookie@example.com").headers["set-cookie"].lower()
    assert all(flag in cookie for flag in ("httponly", "secure", "samesite=lax"))


def test_secrets_are_stored_only_as_hashes(client, new_token):
    sign_up(client, "hash@example.com")
    [user] = in_database(client, select(User).where(User.email == "hash@example.com"))
    assert user.password_hash.startswith("$argon2id$")
    token = new_token()
    hashes = [row.token_hash for row in in_database(client, select(Token))]
    assert token not in hashes and hash_token(token) in hashes


def test_same_email_cannot_sign_up_twice(client):
    sign_up(client, "twice@example.com")
    response = client.post("/api/auth/signup", json={**PERSON, "email": "TWICE@example.com"})
    assert response.status_code == 409


def test_login_and_logout(client):
    sign_up(client, "login@example.com")
    client.cookies.clear()
    assert client.get("/api/profile").status_code == 401
    assert client.post("/api/auth/login", json={"email": "LOGIN@example.com", "password": PERSON["password"]}).is_success
    old_cookie = client.cookies["twiggy_session"]
    assert client.get("/api/profile").is_success
    assert client.post("/api/auth/logout").status_code == 204
    # The token itself must be dead, not just removed from this browser.
    assert client.get("/api/profile", headers=bearer(old_cookie)).status_code == 401


def test_wrong_password_and_unknown_email_look_the_same(client):
    sign_up(client, "real@example.com")
    client.cookies.clear()
    answers = [
        client.post("/api/auth/login", json={"email": email, "password": "wrong password"})
        for email in ("real@example.com", "nobody@example.com")
    ]
    assert [answer.status_code for answer in answers] == [401, 401]
    assert answers[0].json() == answers[1].json()


def test_password_guessing_is_slowed_down(client):
    guess = {"email": "victim@example.com", "password": "guess"}
    codes = [client.post("/api/auth/login", json=guess).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]


def test_expired_token_stops_working(client, new_token):
    token = new_token()

    async def expire():
        async with new_session() as db:
            now = datetime.now(timezone.utc)
            await db.execute(update(Token).where(Token.token_hash == hash_token(token)).values(expires_at=now))
            await db.commit()

    client.portal.call(expire)
    assert client.get("/api/profile", headers=bearer(token)).status_code == 401


def test_changing_the_profile_cancels_old_previews(client):
    sign_up(client, "change@example.com")
    find_cart = select(Cart).join(User).where(User.email == "change@example.com")
    [before] = in_database(client, find_cart)
    new = {"name": "Asha", "address": "New flat", "city": "Pune", "diet": "jain", "allergens": [], "budget": None}
    assert client.put("/api/profile", json=new).json() == {**new, "email": "change@example.com"}
    [after] = in_database(client, find_cart)
    [user] = in_database(client, select(User).where(User.email == "change@example.com"))
    assert after.version == before.version + 1
    assert user.lat == 18.5204  # moved to Pune


def test_users_only_ever_see_themselves(client, call_tool, new_token):
    allergies = {"Pune": ["soy"], "Delhi": ["egg"], "Mumbai": ["dairy"]}
    tokens = {city: new_token(city=city, allergens=allergy) for city, allergy in allergies.items()}

    async def many_at_once():
        # Mixed calls at the same time: nobody may get another user's profile.
        async def one(city):
            reply = await asyncio.to_thread(client.get, "/api/profile", headers=bearer(tokens[city]))
            tool = await asyncio.to_thread(call_tool, "view_cart", None, tokens[city])
            seen_by_tool = tool.json()["result"]["structuredContent"]["allergens_kept_out"]
            return reply.json()["city"] == city and seen_by_tool == allergies[city]

        return await asyncio.gather(*(one(city) for city in list(tokens) * 10))

    assert all(asyncio.run(many_at_once()))


def test_mcp_token_works_and_replaces_the_old_one(client, call_tool):
    sign_up(client, "mcp@example.com")
    first = client.post("/api/mcp-token").json()["token"]
    second = client.post("/api/mcp-token").json()["token"]
    assert call_tool("view_cart", token=first).status_code == 401
    assert call_tool("view_cart", token=second).is_success
    assert client.get("/api/profile").is_success  # the website login is untouched


# ---- POST /api/eval/token: one mistake here would fail every hidden test ----


@pytest.mark.parametrize(
    "body, expected",
    [
        ({"diet": "veg", "allergens": ["peanut"], "city": "Pune", "budget": 500}, ("veg", ["peanut"], "Pune", 500)),
        ({"diet": "eggetarian", "allergens": [], "city": "Delhi", "budget": 1}, ("eggetarian", [], "Delhi", 1)),
        ({"diet": "nonveg"}, ("nonveg", [], "Bengaluru", None)),
        ({"diet": "jain", "allergens": None, "city": None, "budget": None}, ("jain", [], "Bengaluru", None)),
        ({"diet": "Non-Veg", "allergens": "Tree Nuts, milk", "city": "bombay"}, ("nonveg", ["dairy", "tree_nut"], "Mumbai", None)),
        ({"diet": "veg", "city": " ", "extra": "ignored"}, ("veg", [], "Bengaluru", None)),
    ],
)
def test_eval_token_makes_that_profile(client, body, expected):
    response = client.post("/api/eval/token", json=body)
    assert response.status_code == 200
    assert list(response.json()) == ["token"]
    profile = client.get("/api/profile", headers=bearer(response.json()["token"])).json()
    assert (profile["diet"], profile["allergens"], profile["city"], profile["budget"]) == expected


@pytest.mark.parametrize(
    "body, reason",
    [
        ({}, "diet"),
        ({"diet": "vegan"}, "Unknown diet 'vegan'"),
        ({"diet": "veg", "city": "Kolkata"}, "We don't deliver in 'Kolkata'"),
        ({"diet": "veg", "budget": 0}, "budget"),
        ({"diet": "veg", "allergens": [5]}, "Allergens must be"),
    ],
)
def test_eval_token_refuses_instead_of_guessing(client, body, reason):
    response = client.post("/api/eval/token", json=body)
    assert response.status_code == 422
    assert reason in response.json()["detail"]


def test_every_eval_call_makes_a_new_user(new_token):
    assert len({new_token() for _ in range(5)}) == 5


def test_errors_never_repeat_the_password(client):
    response = client.post("/api/auth/signup", json={**PERSON, "password": "abc123"})
    assert response.status_code == 422
    assert "abc123" not in response.text


@pytest.mark.parametrize("change", [{"name": "   "}, {"address": " "}, {"email": "no-at-sign"}, {"name": "a\x00b"}])
def test_blank_or_unstorable_text_is_refused(client, change):
    response = client.post("/api/auth/signup", json={**PERSON, "email": "blank@example.com", **change})
    assert response.status_code == 422, change


def test_guest_gets_a_working_account(client):
    assert client.post("/api/auth/guest").status_code == 201
    first = client.cookies["twiggy_session"]
    assert client.get("/api/profile").json()["name"] == "Guest"
    client.post("/api/auth/guest")
    assert client.cookies["twiggy_session"] != first  # everyone gets their own
