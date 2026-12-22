"""Talk to the AI model, and move to a backup when it fails.

Claude is Genie's main AI (see claude.py). Gemini and OpenRouter are backups.
Those two accept the same "chat completions" format, so one small client over
plain HTTP covers both. We don't use a vendor SDK: importing one takes seconds
on Render's small machine, and this is easier to read.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx2

from app.agent.claude import CLAUDE_URL, Claude
from app.agent.reply import LlmError, Reply
from app.config import settings

logger = logging.getLogger("uvicorn.error")

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
# A model normally starts answering within 5 seconds. In the evals Gemini sometimes hung
# for 30, so after 12 silent seconds we move to the backup model.
TIMEOUT = httpx2.Timeout(12, connect=6)
PAUSE = 2  # seconds before the second round
# The network failed, not the model, so the same model is worth a second try.
DROPPED = (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.RemoteProtocolError, httpx2.ReadError)


@dataclass(frozen=True)
class Provider:
    url: str
    key: str = field(repr=False)  # never printed in a log
    model: str


def providers() -> list[Provider]:
    """In the order we try them. Limits are counted per model, so a second Gemini model helps."""
    found = []
    if settings.claude_api_key:
        found.append(Provider(CLAUDE_URL, settings.claude_api_key, settings.claude_model))
    if settings.gemini_api_key:
        found.append(Provider(GEMINI_URL, settings.gemini_api_key, settings.gemini_model))
        found.append(Provider(GEMINI_URL, settings.gemini_api_key, settings.gemini_backup_model))
    if settings.openrouter_api_key:
        found.append(Provider(OPENROUTER_URL, settings.openrouter_api_key, settings.openrouter_model))
    return found


class Conversation:
    """The model calls of one chat turn. After switching to a backup it stays there."""

    def __init__(self, options: list[Provider] | None = None, transport: httpx2.AsyncBaseTransport | None = None):
        self.options = providers() if options is None else options
        # "Busy" often lasts only a moment, so everyone gets one more chance.
        self.second_round = list(self.options)
        self.http = httpx2.AsyncClient(timeout=TIMEOUT, transport=transport)
        self.claude = Claude(self.http)

    async def close(self) -> None:
        await self.http.aclose()

    async def ask(self, messages: list[dict], tools: list[dict]) -> AsyncIterator[str | Reply]:
        """Yields pieces of text as they arrive, then one Reply."""
        retried = False
        while self.options:
            provider, started = self.options[0], False
            try:
                if provider.url == CLAUDE_URL:
                    parts = self.claude.stream(provider.key, provider.model, messages, tools)
                else:
                    parts = self._stream(provider, messages, tools)
                async for part in parts:
                    started = True
                    yield part
                return
            except (httpx2.HTTPError, LlmError) as error:
                logger.warning("AI model %s failed: %s", provider.model, describe(error))
                if started:
                    # The user has already seen half an answer; starting again would repeat it.
                    raise LlmError("The answer was cut off.") from error
                if isinstance(error, DROPPED) and not retried:
                    retried = True
                    continue
                retried = False
                self.options.pop(0)
                if not self.options and self.second_round:
                    self.options, self.second_round = self.second_round, []
                    await asyncio.sleep(PAUSE)
                if self.options:
                    replace_signatures(messages, self.options[0])
        raise LlmError("No AI model is available.")

    async def _stream(self, provider: Provider, messages: list[dict], tools: list[dict]) -> AsyncIterator[str | Reply]:
        body = {
            "model": provider.model,
            "messages": messages,
            "temperature": 0.2,  # low: we want steady behaviour, not creativity
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            body["tools"] = tools
        text, calls, usage = "", ToolCallBuilder(), {}
        headers = {"Authorization": f"Bearer {provider.key}"}
        async with self.http.stream("POST", provider.url, json=body, headers=headers) as response:
            if response.status_code != 200:
                await response.aread()
                raise LlmError(f"status {response.status_code}: {response.text[:300]}")
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line.removeprefix("data:").strip()
                if data == "[DONE]":
                    break
                chunk = json.loads(data)
                if "error" in chunk:
                    raise LlmError(str(chunk["error"])[:300])
                usage = chunk.get("usage") or usage
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        text += delta["content"]
                        yield delta["content"]
                    for piece in delta.get("tool_calls") or []:
                        calls.add(piece)

        message = {"role": "assistant", "content": text or None}
        if calls.finished:
            message["tool_calls"] = calls.finished
        input_tokens = usage.get("prompt_tokens", 0)
        yield Reply(
            message=message,
            tool_calls=calls.finished,
            input_tokens=input_tokens,
            # Hidden "thinking" is billed as output but isn't always in
            # completion_tokens, so we subtract from the total instead.
            output_tokens=max(usage.get("total_tokens", 0) - input_tokens, usage.get("completion_tokens", 0)),
            model=provider.model,
        )


class ToolCallBuilder:
    """Joins the pieces of streamed tool calls."""

    def __init__(self):
        self.finished: list[dict] = []
        self.by_index: dict[int, dict] = {}

    def add(self, piece: dict) -> None:
        index = piece.get("index", 0)
        call = self.by_index.get(index)
        # Some models send several calls that all say index 0. A new id means a new call.
        if call is None or (piece.get("id") and call["id"] and piece["id"] != call["id"]):
            call = {"id": "", "type": "function", "function": {"name": "", "arguments": ""}}
            self.by_index[index] = call
            self.finished.append(call)
        call["id"] = piece.get("id") or call["id"] or f"call_{len(self.finished)}"
        # Gemini signs its tool calls here and rejects the next request without it.
        if "extra_content" in piece:
            call["extra_content"] = piece["extra_content"]
        function = piece.get("function") or {}
        call["function"]["name"] += function.get("name") or ""
        call["function"]["arguments"] += function.get("arguments") or ""


# Google's documented value for a tool call that another model made.
NO_SIGNATURE = {"google": {"thought_signature": "skip_thought_signature_validator"}}


def replace_signatures(messages: list[dict], provider: Provider) -> None:
    """Make earlier tool calls acceptable to the model we are switching to.

    Gemini answers 400 if a tool call in this turn has no signature at all, so
    removing it isn't enough. Other providers don't know the field.
    """
    for message in messages:
        for call in message.get("tool_calls") or []:
            call.pop("extra_content", None)
            if provider.url == GEMINI_URL:
                call["extra_content"] = NO_SIGNATURE


def describe(error: Exception) -> str:
    return str(error) if isinstance(error, LlmError) else type(error).__name__


def simple_schema(schema: dict) -> dict:
    """Shorten a tool's input schema: fewer tokens, and nothing a model's parser trips over."""
    if "anyOf" in schema:  # "text or null" -> "text"
        real = next(option for option in schema["anyOf"] if option.get("type") != "null")
        schema = {**{key: value for key, value in schema.items() if key != "anyOf"}, **real}
    kept = {key: schema[key] for key in ("type", "description", "enum", "required") if key in schema}
    if "properties" in schema:
        kept["properties"] = {name: simple_schema(value) for name, value in schema["properties"].items()}
    if "items" in schema:
        kept["items"] = simple_schema(schema["items"])
    return kept
