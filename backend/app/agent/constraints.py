"""Read allergies, diet and price limits from a message, without an AI.

The AI reads them too. This is the safety net: an allergy written in a normal
way is saved even if the AI misses it. It only looks for clear wording, because
a wrong guess would hide food from the user for no reason.
"""

import re
from dataclasses import dataclass, field

from app.services.guardrails import strictest
from app.services.normalise import PHRASES, WORD_TO_ALLERGENS, words_of

ALLERGY_CUES = {"allergic", "allergy"}
AVOID_CUES = {"no", "without", "avoid"}
# After the word: "peanut free", "peanuts mat dalna", "nuts vaddu"
AFTER_CUES = {"free", "mat", "nahi", "nahin", "vaddu", "allergy", "allergic", "intolerant"}
JOINING = {",", "and", "or", "any", "to", "the", "of", "a", "is", "are", "se", "ki", "ka", "aur", "ya", "have", "with"}

# "No ice cream" is a wish, not a dairy allergy. So after a plain "no" or
# "without", only words that name an allergen itself count.
ALLERGEN_ITSELF = set(
    "dairy milk lactose egg gluten wheat peanut groundnut nut almond cashew walnut pistachio "
    "soy soya shellfish seafood prawn shrimp fish".split()
)
ANY_ALLERGEN = {**WORD_TO_ALLERGENS, "fish": ["fish"]}


@dataclass
class Constraints:
    allergens: list[str] = field(default_factory=list)
    diet: str | None = None
    price_limit: int | None = None
    removes_price_limit: bool = False


def _tokens(message: str) -> list[str]:
    """Singular words, with commas and full stops kept, and "tree nut" as one word."""
    text = re.sub(r"[.;!?\n]| but ", " . ", f" {message.lower()} ").replace(",", " , ")
    tokens = [part if part in {",", "."} else word for part in text.split() for word in (words_of(part) or ["."])]
    joined = f" {' '.join(tokens)} "
    for phrase in PHRASES:
        joined = joined.replace(f" {phrase} ", f" {phrase.replace(' ', '_')} ")
    return joined.split()


def _meaning(token: str) -> list[str]:
    phrase = token.replace("_", " ")
    return [PHRASES[phrase]] if phrase in PHRASES else ANY_ALLERGEN.get(token, [])


def read_allergens(message: str) -> list[str]:
    tokens = _tokens(message)
    found: set[str] = set()
    cue = None  # the cue we are inside: "no peanuts, dairy or soy"
    run: list[str] = []  # allergens just seen, in case a cue follows: "nut and dairy free"

    for i, token in enumerate(tokens):
        before = tokens[i - 1] if i else "."
        meaning = _meaning(token)
        if meaning:
            run.append(token)
            if cue == "allergy" or (cue == "avoid" and (token in ALLERGEN_ITSELF or "_" in token)):
                found.update(meaning)
            continue
        if token in AFTER_CUES and run:
            is_allergy = token in ALLERGY_CUES
            for earlier in run:
                if is_allergy or earlier in ALLERGEN_ITSELF or "_" in earlier:
                    found.update(_meaning(earlier))
        if token in ALLERGY_CUES:
            # "not allergic to", "no allergy"
            cue = None if before in {"not", "no", "never", "isn", "non"} else "allergy"
            run = []
        elif token in AVOID_CUES:
            # "No, egg fried rice" is an answer followed by a dish.
            cue = None if i + 1 < len(tokens) and tokens[i + 1] in {",", "."} else "avoid"
            run = []
        elif token not in JOINING:
            cue, run = None, []
    return sorted(found)


DIET_WORD = r"(?P<diet>vegetarian|veg|jain|eggetarian)"
DIET_ABOUT_ME = re.compile(rf"\b(?:i am|i'm|im|we are|we're|i eat only|only|strictly)\s+(?:an?\s+|pure\s+|strict\s+)*{DIET_WORD}\b")
DIET_OF_MEAL = re.compile(rf"(?<!non )(?<!non-)\b{DIET_WORD}\s+(?:food|meal|dinner|lunch|breakfast|snack|dish|thali|khana)")


def read_diet(message: str) -> str | None:
    text = " ".join(message.lower().split())
    diets = [match["diet"] for pattern in (DIET_ABOUT_ME, DIET_OF_MEAL) for match in pattern.finditer(text)]
    return strictest(*("veg" if diet == "vegetarian" else diet for diet in diets)) if diets else None


MONEY = r"(?:rs\.?|₹|inr|rupees)?\s*"
NUMBER = r"(?P<number>\d[\d,]*+)\s*(?P<thousand>k\b)?\s*(?:/-|rs\b\.?|₹|rupees|rupaye|bucks)?\s*"
# "Under 30 minutes" and "300 each" are not limits on the whole order.
NOT_MONEY = r"(?!\s*(?:-|min|km|kilomet|cal|kcal|g\b|gram|hour|hr|%|star|rating|people|person|per\b|each))"
LIMIT_BEFORE = re.compile(
    r"\b(?:under|below|within|less than|up ?to|max(?:imum)?|at most|(?:not|no) more than|budget(?: is| of)?)\s*"
    + MONEY + NUMBER + NOT_MONEY
)  # fmt: skip
LIMIT_AFTER = re.compile(NUMBER + r"(?:ke andar|ke under|se kam|lopu|max\b|or less|budget)")
NO_LIMIT = re.compile(r"\b(?:no (?:price |budget )?limit|any price|price (?:doesn'?t|does not) matter)\b")
SMALLEST_LIMIT = 50  # "under 5" is never a price for food here


def read_price_limit(message: str) -> int | None:
    """The last limit in the message: "under 300, ok make it under 500" means 500."""
    text = " ".join(message.lower().split())
    matches = sorted([*LIMIT_BEFORE.finditer(text), *LIMIT_AFTER.finditer(text)], key=lambda match: match.start())
    limits = [int(m["number"].replace(",", "")) * (1000 if m["thousand"] else 1) for m in matches]
    limits = [limit for limit in limits if SMALLEST_LIMIT <= limit <= 100_000]
    return limits[-1] if limits else None


def read_constraints(message: str) -> Constraints:
    limit = read_price_limit(message)
    return Constraints(
        allergens=read_allergens(message),
        diet=read_diet(message),
        price_limit=limit,
        removes_price_limit=limit is None and bool(NO_LIMIT.search(message.lower())),
    )
