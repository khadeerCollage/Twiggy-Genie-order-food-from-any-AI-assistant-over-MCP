"""What every AI model gives back, whichever company runs it."""

from dataclasses import dataclass


@dataclass
class Reply:
    """One complete answer from the model."""

    message: dict  # exactly what goes back into the conversation
    tool_calls: list[dict]
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""


class LlmError(Exception):
    """No model could answer."""
