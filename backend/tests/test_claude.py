"""The Claude client, against a fake server."""

import asyncio
import json

import httpx2
import pytest

from app.agent import llm
from app.agent.claude import API_VERSION, CLAUDE_URL
from app.agent.llm import GEMINI_URL, Conversation, LlmError, Provider, Reply, providers

HAIKU = Provider(CLAUDE_URL, "secret-key", "claude-haiku-5-5")
GEMINI = Provider(GEMINI_URL, "other-key", "gemini")
TOOLS = [{"type": "function", "function": {"name": "view_cart", "description": "d", "parameters": {"type": "object"}}}]
START = [{"role": "system", "content": "RULES"}, {"role": "user", "content": "hi"}]


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(llm, "PAUSE", 0)


def events(*blocks, stop="end_turn"):
    """blocks: (first content_block, its deltas)."""
    usage = {"input_tokens": 10, "cache_creation_input_tokens": 200, "cache_read_input_tokens": 3000, "output_tokens": 1}
    found = [{"type": "message_start", "message": {"usage": usage}}, {"type": "ping"}]
    for index, (block, deltas) in enumerate(blocks):
        found.append({"type": "content_block_start", "index": index, "content_block": block})
        found += [{"type": "content_block_delta", "index": index, "delta": delta} for delta in deltas]
        found.append({"type": "content_block_stop", "index": index})
    if stop:
        found += [{"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 55}}, {"type": "message_stop"}]
    return found


def body(found):
    return 200, "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in found)


def text(*pieces):
    return {"type": "text", "text": ""}, [{"type": "text_delta", "text": piece} for piece in pieces]


THOUGHT = (
    {"type": "thinking", "thinking": "", "signature": ""},
    [{"type": "thinking_delta", "thinking": ""}, {"type": "signature_delta", "signature": "signed"}],
)


def call(id, name, *pieces):
    deltas = [{"type": "input_json_delta", "partial_json": piece} for piece in pieces]
    return {"type": "tool_use", "id": id, "name": name, "input": {}}, deltas


def run(steps, answers, options=(HAIKU, GEMINI)):
    """steps: a list of (messages to add, tools). Returns the replies, all parts, and the requests sent."""
    sent = []

    def server(request):
        sent.append(request)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return httpx2.Response(answer[0], text=answer[1])

    async def go():
        conversation = Conversation(list(options), transport=httpx2.MockTransport(server))
        messages, replies, parts = [], [], []
        try:
            for added, tools in steps:
                messages += added
                async for part in conversation.ask(messages, tools):
                    parts.append(part)
                replies.append(parts[-1])
                messages.append(replies[-1].message)
        finally:
            await conversation.close()
        return replies, parts

    return *asyncio.run(go()), sent


def sent_body(request):
    return json.loads(request.content)


def result(id, content="ok"):
    return {"role": "tool", "tool_call_id": id, "content": content}


def test_text_arrives_in_pieces_and_every_token_is_counted():
    _, parts, sent = run([(START, TOOLS)], [body(events(THOUGHT, text("Hel", "lo")))])
    assert parts[:2] == ["Hel", "lo"]
    assert parts[2] == Reply({"role": "assistant", "content": "Hello"}, [], 3210, 55, "claude-haiku-5-5")
    request = sent_body(sent[0])
    assert sent[0].headers["x-api-key"] == "secret-key" and sent[0].headers["anthropic-version"] == API_VERSION
    assert request["system"] == "RULES" and request["messages"] == [{"role": "user", "content": "hi"}]
    assert request["output_config"] == {"effort": "medium"}
    assert request["tools"] == [{"name": "view_cart", "description": "d", "input_schema": {"type": "object"}}]
    assert "temperature" not in request  # Claude answers 400 to it


def test_thoughts_go_back_unchanged_and_results_share_one_message():
    first = events(THOUGHT, call("a", "view_cart"), call("b", "get_menu", '{"restaurant_', 'id": "R001"}'), stop="tool_use")
    replies, _, sent = run([(START, TOOLS), ([result("b", "menu"), result("a", "cart")], TOOLS)], [body(first), body(events(text("ok")))])
    calls = replies[0].tool_calls
    assert [json.loads(c["function"]["arguments"]) for c in calls] == [{}, {"restaurant_id": "R001"}]
    assert "signed" not in json.dumps(replies[0].message)  # other models never see Claude's thoughts
    _, assistant, results = sent_body(sent[1])["messages"]
    assert assistant["content"] == [
        {"type": "thinking", "thinking": "", "signature": "signed"},
        {"type": "tool_use", "id": "a", "name": "view_cart", "input": {}},
        {"type": "tool_use", "id": "b", "name": "get_menu", "input": {"restaurant_id": "R001"}},
    ]
    assert results["role"] == "user" and [r["tool_use_id"] for r in results["content"]] == ["b", "a"]


def test_on_the_last_step_tools_are_forbidden_but_still_listed():
    first = events(call("a", "view_cart"), stop="tool_use")
    _, _, sent = run([(START, TOOLS), ([result("a")], [])], [body(first), body(events(text("ok")))])
    before, after = sent_body(sent[0]), sent_body(sent[1])
    assert after["tools"] == before["tools"] and after["tool_choice"] == {"type": "none"} and "tool_choice" not in before


def test_history_that_starts_in_the_middle_begins_with_the_user():
    history = [{"role": "assistant", "content": "cut"}, {"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
    _, _, sent = run([([START[0], *history, START[1]], TOOLS)], [body(events(text("ok")))])
    assert [m["content"] for m in sent_body(sent[0])["messages"]] == ["a", "b", "hi"]


GEMINI_OK = (200, 'data: {"choices": [{"delta": {"content": "ok"}}]}\n\ndata: [DONE]\n\n')


@pytest.mark.parametrize(
    "failure",
    [
        (529, "overloaded"),
        (400, "Your credit balance is too low"),
        (401, "bad key"),
        body([{"type": "error", "error": {"type": "overloaded_error"}}]),
        body(events(THOUGHT, stop="refusal")),
        body(events(call("a", "add_to_cart", '{"dish_id": "D00'), stop="max_tokens")),
        body(events(call("a", "add_to_cart", '{"dish_id": '), stop="tool_use")),
        body(events(call("a", "view_cart"), stop=None)),  # the connection closed early
        httpx2.ReadTimeout("slow"),
    ],
)
def test_gemini_takes_over_whenever_claude_fails(failure):
    replies, _, sent = run([(START, TOOLS)], [failure, GEMINI_OK])
    assert replies[0].model == "gemini" and replies[0].tool_calls == []
    assert "secret-key" not in str(sent[1].headers) and sent[1].headers["authorization"] == "Bearer other-key"


def test_gemini_can_take_over_in_the_middle_of_a_turn():
    first = events(THOUGHT, call("a", "view_cart"), stop="tool_use")
    replies, _, sent = run([(START, TOOLS), ([result("a")], TOOLS)], [body(first), (529, ""), GEMINI_OK])
    assert replies[1].model == "gemini"
    handed_over = sent_body(sent[2])["messages"][2]["tool_calls"][0]
    assert handed_over["function"] == {"name": "view_cart", "arguments": "{}"} and "extra_content" in handed_over


def test_claude_can_continue_what_gemini_started():
    piece = {"index": 0, "id": "g", "function": {"name": "view_cart", "arguments": "not json"}}
    gemini_calls = (200, f"data: {json.dumps({'choices': [{'delta': {'tool_calls': [piece]}}]})}\n\ndata: [DONE]\n\n")
    answers = [(529, ""), gemini_calls, (503, ""), body(events(text("ok")))]
    replies, _, sent = run([(START, TOOLS), ([result("g")], TOOLS)], answers)
    assert replies[1].model == "claude-haiku-5-5"
    assert sent_body(sent[3])["messages"][1]["content"] == [{"type": "tool_use", "id": "g", "name": "view_cart", "input": {}}]


def test_half_an_answer_is_not_started_again():
    with pytest.raises(LlmError, match="cut off"):
        run([(START, TOOLS)], [body(events(text("Here"), stop=None)), GEMINI_OK])


def test_the_workspace_is_named_only_when_it_is_set(monkeypatch):
    _, _, sent = run([(START, TOOLS)], [body(events(text("ok")))])
    assert "anthropic-workspace-id" not in sent[0].headers
    monkeypatch.setattr(llm.settings, "claude_workspace_id", "wrkspc_1")
    _, _, sent = run([(START, TOOLS)], [body(events(text("ok")))])
    assert sent[0].headers["anthropic-workspace-id"] == "wrkspc_1"


def test_claude_comes_first_only_with_a_key(monkeypatch):
    monkeypatch.setattr(llm.settings, "gemini_api_key", "g")
    monkeypatch.setattr(llm.settings, "openrouter_api_key", "")
    monkeypatch.setattr(llm.settings, "claude_api_key", "")
    assert [p.url for p in providers()] == [GEMINI_URL, GEMINI_URL]
    monkeypatch.setattr(llm.settings, "claude_api_key", "c")
    assert [p.url for p in providers()] == [CLAUDE_URL, GEMINI_URL, GEMINI_URL]
