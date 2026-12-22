"""Talk to Claude.

The rest of Genie keeps the conversation in the "chat completions" format that
Gemini and OpenRouter use. Claude has its own format, so this file translates
in both directions and nothing else has to know.

Plain HTTP here too: Anthropic's own library took 11 seconds to import on a
laptop, and Render's free machine is much slower than that.
"""

import json
from collections.abc import AsyncIterator

import httpx2

from app.agent.reply import LlmError, Reply
from app.config import settings

CLAUDE_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
MAX_TOKENS = 8000  # thinking counts too. Genie's answers are short, so this is only a cost limit


class Claude:
    """The Claude calls of one chat turn."""

    def __init__(self, http: httpx2.AsyncClient):
        self.http = http
        self.tools: list[dict] = []
        # Claude thinks before it calls a tool, and wants those thoughts back
        # unchanged with the tool's result. Kept here under the id of the first call.
        self.originals: dict[str, list[dict]] = {}

    async def stream(
        self, key: str, model: str, messages: list[dict], tools: list[dict]
    ) -> AsyncIterator[str | Reply]:
        """Yields pieces of text as they arrive, then one Reply."""
        if tools:
            self.tools = [to_claude_tool(tool) for tool in tools]
        body = {
            "model": model,
            "max_tokens": MAX_TOKENS,
            "output_config": {"effort": settings.claude_effort},
            "system": messages[0]["content"],
            "messages": self.to_claude_messages(messages[1:]),
            "cache_control": {"type": "ephemeral"},  # the next step of this turn rereads all this at a tenth of the price
            "stream": True,
        }
        if self.tools:
            body["tools"] = self.tools
            if not tools:  # the last step. The list must stay the same, so we forbid using it instead
                body["tool_choice"] = {"type": "none"}

        answer = Answer()
        headers = {"x-api-key": key, "anthropic-version": API_VERSION}
        if settings.claude_workspace_id:
            headers["anthropic-workspace-id"] = settings.claude_workspace_id
        async with self.http.stream("POST", CLAUDE_URL, json=body, headers=headers) as response:
            if response.status_code != 200:
                await response.aread()
                raise LlmError(f"status {response.status_code}: {response.text[:300]}")
            async for line in response.aiter_lines():
                if line.startswith("data:"):
                    text = answer.add(json.loads(line.removeprefix("data:")))
                    if text:
                        yield text

        if answer.stop_reason not in ("end_turn", "tool_use"):
            # Cut off, too long, or declined. Its tool calls may be incomplete, so none of them may run.
            raise LlmError(f"stopped early: {answer.stop_reason}")
        calls = answer.tool_calls()
        if calls:
            self.originals[calls[0]["id"]] = answer.content()
        message = {"role": "assistant", "content": answer.text() or None} | ({"tool_calls": calls} if calls else {})
        yield Reply(message, calls, answer.input_tokens, answer.output_tokens, model)

    def to_claude_messages(self, messages: list[dict]) -> list[dict]:
        turns: list[dict] = []
        for message in messages:
            if message["role"] == "tool":
                result = {"type": "tool_result", "tool_use_id": message["tool_call_id"], "content": message["content"]}
                if isinstance(turns[-1]["content"], list) and turns[-1]["role"] == "user":
                    turns[-1]["content"].append(result)  # results of one step belong in one message
                else:
                    turns.append({"role": "user", "content": [result]})
            elif message.get("tool_calls"):
                first = message["tool_calls"][0]["id"]
                turns.append({"role": "assistant", "content": self.originals.get(first) or to_claude_calls(message)})
            elif turns or message["role"] == "user":  # a conversation must start with the user
                turns.append({"role": message["role"], "content": message["content"]})
        return turns


class Answer:
    """Joins the pieces of one streamed answer."""

    def __init__(self):
        self.blocks: dict[int, dict] = {}
        self.arguments: dict[int, str] = {}  # tool arguments arrive as pieces of JSON text
        self.stop_reason: str | None = None
        self.input_tokens = 0
        self.output_tokens = 0

    def add(self, event: dict) -> str:
        """Take one event. Returns text to show the user, if there is any."""
        kind = event["type"]
        if kind == "error":
            raise LlmError(str(event["error"])[:300])
        if kind == "message_start":
            usage = event["message"]["usage"]
            names = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
            self.input_tokens = sum(usage.get(name) or 0 for name in names)
        elif kind == "message_delta":
            self.stop_reason = event["delta"].get("stop_reason")
            self.output_tokens = (event.get("usage") or {}).get("output_tokens", 0)  # the total so far, thinking included
        elif kind == "content_block_start":
            self.blocks[event["index"]] = event["content_block"]
        elif kind == "content_block_delta":
            block, delta = self.blocks[event["index"]], event["delta"]
            if delta["type"] == "text_delta":
                block["text"] += delta["text"]
                return delta["text"]
            if delta["type"] == "input_json_delta":
                self.arguments[event["index"]] = self.arguments.get(event["index"], "") + delta["partial_json"]
            elif delta["type"] == "thinking_delta":
                block["thinking"] = block.get("thinking", "") + delta["thinking"]
            elif delta["type"] == "signature_delta":
                block["signature"] = delta["signature"]
        return ""

    def content(self) -> list[dict]:
        """The whole answer in Claude's format, ready to be sent back."""
        for index, text in self.arguments.items():
            if text:
                try:
                    self.blocks[index]["input"] = json.loads(text)
                except ValueError as error:
                    raise LlmError("broken tool arguments") from error
        return [block for block in self.blocks.values() if block["type"] != "text" or block["text"].strip()]

    def text(self) -> str:
        return "".join(block["text"] for block in self.blocks.values() if block["type"] == "text")

    def tool_calls(self) -> list[dict]:
        """The calls in the format the rest of Genie uses."""
        return [
            {"id": b["id"], "type": "function", "function": {"name": b["name"], "arguments": json.dumps(b["input"])}}
            for b in self.content()
            if b["type"] == "tool_use"
        ]


def to_claude_tool(tool: dict) -> dict:
    function = tool["function"]
    return {"name": function["name"], "description": function["description"], "input_schema": function["parameters"]}


def to_claude_calls(message: dict) -> list[dict]:
    """Tool calls that another model made, before we switched to Claude."""
    blocks = [{"type": "text", "text": message["content"]}] if message.get("content") else []
    for call in message["tool_calls"]:
        try:
            arguments = json.loads(call["function"]["arguments"] or "{}")
        except ValueError:
            arguments = {}
        arguments = arguments if isinstance(arguments, dict) else {}
        blocks.append({"type": "tool_use", "id": call["id"], "name": call["function"]["name"], "input": arguments})
    return blocks
