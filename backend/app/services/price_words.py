"""Find a price limit in ordinary words: "under 300", "300 ke andar", "budget is 1k"."""

import re

MONEY = r"(?:rs\.?|₹|inr|rupees)?\s*"
NUMBER = r"(?P<number>\d[\d,]*+)\s*(?P<thousand>k\b)?\s*(?:/-|rs\b\.?|₹|rupees|rupaye|bucks)?\s*"
# "Under 30 minutes" and "300 each" are not limits on the whole order.
NOT_MONEY = r"(?!\s*(?:-|min|km|kilomet|cal|kcal|g\b|gram|hour|hr|%|star|rating|people|person|per\b|each))"
LIMIT_BEFORE = re.compile(
    r"\b(?:under|below|within|less than|cheaper than|up ?to|max(?:imum)?|at most|(?:not|no) more than|"
    r"(?:not|never) (?:over|above|exceed(?:ing)?)|(?:don'?t|do not|won'?t|not)(?: want to| wanna)? spend more than|"
    r"spend|make it|"
    r"(?:budget|limit)(?: is| of| to)?)\s*" + MONEY + NUMBER + NOT_MONEY
)  # fmt: skip
LIMIT_AFTER = re.compile(NUMBER + r"(?:ke andar|ke under|se kam|se zyada nahi|lopu|max\b|or less|or under|or below|budget|is (?:ok|okay|fine))")
NO_LIMIT = re.compile(
    r"\b(?:no (?:price |budget )?limit|any price|price (?:doesn'?t|does not) matter|anyway|"
    r"(?:ignore|forget|remove|drop) (?:the |my )?(?:price |budget )?(?:limit|budget|price))\b"
)
SMALLEST_LIMIT = 50  # "under 5" is never a price for food here
LARGEST_LIMIT = 100_000


def _limits(text: str) -> list[tuple[int, re.Match]]:
    """Every limit in the text, in order, with where it was found."""
    matches = sorted([*LIMIT_BEFORE.finditer(text), *LIMIT_AFTER.finditer(text)], key=lambda match: match.start())
    found = [(int(m["number"].replace(",", "")) * (1000 if m["thousand"] else 1), m) for m in matches]
    return [(limit, match) for limit, match in found if SMALLEST_LIMIT <= limit <= LARGEST_LIMIT]


def read_price_limit(text: str) -> int | None:
    """The last limit counts: "under 300, ok make it under 500" means 500."""
    limits = _limits(" ".join(text.lower().split()))
    return limits[-1][0] if limits else None


def take_price_limit(text: str) -> tuple[str, int | None]:
    """The limit, and the text without it: "dessert under 150" -> ("dessert", 150)."""
    text = " ".join(text.lower().split())
    limits = _limits(text)
    for _, match in reversed(limits):
        text = f"{text[: match.start()]} {text[match.end() :]}"
    return " ".join(text.split()), limits[-1][0] if limits else None


def lifts_price_limit(text: str) -> bool:
    return bool(NO_LIMIT.search(text.lower().replace("’", "'")))
