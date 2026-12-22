"""The AI client, against a fake server: streaming, signatures and backups."""

import asyncio
import json

import httpx2
import pytest

from app.agent import llm
from app.agent.llm import GEMINI_URL, NO_SIGNATURE, Conversation, LlmError, Provider, Reply, simple_schema

@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(llm, "PAUSE", 0)


MAIN = Provider("https://ai.example/main", "secret-key", "main")
BACKUP = Provider("https://ai.example/backup", "secret-key", "backup")


def sse(*chunks):
    return "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"


def delta(**content):
    return {"choices": [{"delta": content}]}


def ask(answers, options=(MAIN, BACKUP), messages=None):
    """answers: {model: (status, body) or an exception}. Returns the parts and the requests sent."""
    sent = []

    def server(request):
        sent.append(json.loads(request.content))
        answer = answers[sent[-1]["model"]]
        if isinstance(answer, list):  # a different answer each time
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return httpx2.Response(answer[0], text=answer[1])

    async def run():
        conversation = Conversation(list(options), transport=httpx2.MockTransport(server))
        try:
            return [part async for part in conversation.ask(messages or [{"role": "user", "content": "hi"}], [])]
        finally:
            await conversation.close()

    return asyncio.run(run()), sent


def test_text_arrives_in_pieces_and_tokens_include_thinking():
    usage = {"prompt_tokens": 100, "completion_tokens": 5, "total_tokens": 125}
    parts, _ = ask({"main": (200, sse(delta(content="Hel"), delta(content="lo"), {"choices": [], "usage": usage}))})
    assert parts[:2] == ["Hel", "lo"]
    assert parts[2].message == {"role": "assistant", "content": "Hello"}
    assert (parts[2].input_tokens, parts[2].output_tokens, parts[2].model) == (100, 25, "main")


def test_tool_calls_keep_their_signature():
    signature = {"google": {"thought_signature": "abc"}}
    first = {"index": 0, "id": "a", "function": {"name": "view_cart", "arguments": ""}, "extra_content": signature}
    more = {"index": 0, "function": {"arguments": "{}"}}
    second = {"index": 0, "id": "b", "function": {"name": "get_menu", "arguments": '{"restaurant_id": "R001"}'}}
    parts, _ = ask({"main": (200, sse(delta(tool_calls=[first]), delta(tool_calls=[more, second])))})
    calls = parts[0].message["tool_calls"]
    assert [call["function"]["name"] for call in calls] == ["view_cart", "get_menu"]
    assert calls[0]["extra_content"] == signature and calls[0]["function"]["arguments"] == "{}"
    assert parts[0].message["content"] is None


@pytest.mark.parametrize(
    "failure",
    [(429, "quota"), (503, "busy"), (200, sse({"error": {"message": "overloaded"}})), httpx2.ConnectTimeout("slow")],
)
def test_a_failing_model_is_replaced_by_the_backup(failure):
    signed = {"role": "assistant", "content": None, "tool_calls": [{"id": "a", "extra_content": {"x": 1}}]}
    parts, sent = ask({"main": failure, "backup": (200, sse(delta(content="ok")))}, messages=[signed])
    assert isinstance(parts[-1], Reply) and parts[-1].model == "backup"
    assert "extra_content" in sent[0]["messages"][0]["tool_calls"][0]
    assert "extra_content" not in sent[-1]["messages"][0]["tool_calls"][0]


def test_a_gemini_backup_gets_a_placeholder_signature():
    """Without one Gemini answers 400, so the backup failed exactly when it was needed."""
    signed = {"role": "assistant", "content": None, "tool_calls": [{"id": "a", "extra_content": {"x": 1}}]}
    backup = Provider(GEMINI_URL, "secret-key", "backup")
    answers = {"main": (429, "quota"), "backup": (200, sse(delta(content="ok")))}
    _, sent = ask(answers, options=(MAIN, backup), messages=[signed])
    assert sent[-1]["messages"][0]["tool_calls"][0]["extra_content"] == NO_SIGNATURE


def test_a_dropped_connection_is_tried_again_on_the_same_model():
    dropped = httpx2.RemoteProtocolError("gone")
    parts, sent = ask({"main": [dropped, (200, sse(delta(content="ok")))]})
    assert parts[-1].model == "main" and len(sent) == 2
    _, sent = ask({"main": [dropped, dropped], "backup": (200, sse(delta(content="ok")))})
    assert [request["model"] for request in sent] == ["main", "main", "backup"]


def test_when_everything_fails():
    with pytest.raises(LlmError):
        ask({"main": (500, ""), "backup": (500, "")})
    with pytest.raises(LlmError, match="No AI model"):
        ask({}, options=())


def test_when_all_are_busy_everyone_gets_one_more_chance():
    busy, answer = (503, "high demand"), (200, sse(delta(content="ok")))
    parts, sent = ask({"main": [busy, answer], "backup": busy})
    assert parts[-1].model == "main"
    assert [request["model"] for request in sent] == ["main", "backup", "main"]
    with pytest.raises(LlmError):  # but not for ever
        ask({"main": busy, "backup": busy})


def test_half_an_answer_is_not_started_again():
    with pytest.raises(LlmError, match="cut off"):
        ask({"main": (200, sse(delta(content="Here"), {"error": "x"})), "backup": (200, sse(delta(content="Here is")))})


def test_the_key_is_never_printed():
    assert "secret-key" not in repr(MAIN)


def test_schema_is_shortened():
    schema = {
        "type": "object",
        "title": "args",
        "properties": {"n": {"anyOf": [{"type": "integer"}, {"type": "null"}], "default": None, "description": "Number"}},
    }
    assert simple_schema(schema) == {
        "type": "object",
        "properties": {"n": {"type": "integer", "description": "Number"}},
    }
