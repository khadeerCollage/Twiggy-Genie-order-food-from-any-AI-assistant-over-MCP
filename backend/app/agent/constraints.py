"""Read allergies, diet and price limits from a message, without an AI.

The AI reads them too. This is the safety net: an allergy written in a normal
way is saved even if the AI misses it. It only looks for clear wording, because
a wrong guess would hide food from the user for no reason.
"""

import re
from dataclasses import dataclass, field

from app.services.guardrails import strictest
from app.services.normalise import PHRASES, WORD_TO_ALLERGENS, words_of
from app.services.price_words import lifts_price_limit, read_price_limit

# "Not allergic to milk", "I don't have any allergies": removed first, up to the
# next comma or "but", so the words in it can't be read as an allergy.
NO_ALLERGY = re.compile(
    r"\b(?:no|not|isn't|don't have|do not have|dont have|without|never)\s+"
    r"(?:(?:any|a|an|known|food|really|actually|had|having)\s+)*allerg\w*[^,.;!?\n]*?(?=[,.;!?\n]|\bbut\b|$)"
)
# "I can't eat peanuts" is as strong as an allergy.
CANNOT_EAT = re.compile(
    r"\b(?:can't|cant|cannot|can not|don't|dont|do not|never|shouldn't|must not|mustn't)\s+"
    r"(?:eat|have|take|tolerate|digest|add|put|include|use)\b"
)
ALLERGY_CUES = {"allergic", "allergy", "CANNOT"}
AVOID_CUES = {"no", "without", "avoid"}
# After the word: "peanut free", "peanut intolerance", "peanuts mat dalna", "nuts vaddu"
AFTER_CUES = {"free", "mat", "nahi", "nahin", "vaddu", "allergy", "allergic", "intolerant", "intolerance"}
JOINING = set(
    ", : and or any to the of a is are se ki ka aur ya have with all both raw kind type also my severe product item "
    "anything containing".split()
)
# If one of these follows, the word is part of a dish: "no nuts, egg biryani please".
DISH_WORDS = set(
    "biryani curry rice fried fry masala noodle roll dosa idli vada paratha tikka makhani manchurian salad chaat "
    "khichdi pulao shake chikki wrap sandwich bhurji pakora thali soup kebab korma sambar pav puri custard".split()
)
# "No ice cream" is a wish, not a dairy allergy. So after a plain "no" or
# "without", only words that name an allergen itself count.
ALLERGEN_ITSELF = set(
    "dairy milk lactose egg gluten wheat peanut groundnut nut treenut almond cashew walnut pistachio "
    "soy soya shellfish crustacean seafood prawn shrimp fish".split()
)


@dataclass
class Constraints:
    allergens: list[str] = field(default_factory=list)
    diet: str | None = None
    price_limit: int | None = None
    removes_price_limit: bool = False


def _clean(message: str) -> str:
    """Lowercase, one kind of space, and the straight apostrophe that phones don't type."""
    return " ".join(message.lower().replace("’", "'").split())


def _tokens(message: str) -> list[str]:
    """Singular words, with commas, colons and full stops kept, and "tree nut" as one word."""
    text = NO_ALLERGY.sub(" . ", message)
    text = CANNOT_EAT.sub(" CANNOT ", text)
    text = re.sub(r"[.;!?]| but ", " . ", f" {text} ")
    text = re.sub(r"[&+/]", " and ", text)
    text = re.sub(r"([,:])", r" \1 ", text)
    keep = {",", ":", ".", "CANNOT"}
    tokens = [word for part in text.split() for word in ([part] if part in keep else words_of(part))]
    joined = f" {' '.join(tokens)} "
    for phrase in PHRASES:
        joined = joined.replace(f" {phrase} ", f" {phrase.replace(' ', '_')} ")
    return joined.split()


def _meaning(token: str) -> list[str]:
    phrase = token.replace("_", " ")
    return [PHRASES[phrase]] if phrase in PHRASES else WORD_TO_ALLERGENS.get(token, [])


def _is_part_of_a_dish(tokens: list[str], i: int) -> bool:
    """"egg biryani", and "paneer butter masala" where two allergens come first."""
    while i < len(tokens) and _meaning(tokens[i]):
        i += 1
    return i < len(tokens) and tokens[i] in DISH_WORDS


def read_allergens(message: str) -> list[str]:
    tokens = _tokens(_clean(message))
    found: set[str] = set()
    if {"celiac", "coeliac"} & set(tokens):
        found.add("gluten")
    cue = None  # the cue we are inside: "no peanuts, dairy or soy"
    run: list[str] = []  # allergens just seen, in case a cue follows: "nut and dairy free"

    for i, token in enumerate(tokens):
        meaning = _meaning(token)
        if meaning:
            first = not run
            run.append(token)
            # The first word after "allergic to" always counts. Later ones, and
            # anything after a plain "no", may be the dish they want instead.
            if (cue == "avoid" or not first) and _is_part_of_a_dish(tokens, i):
                cue, run = None, []
            elif cue == "allergy" or (cue == "avoid" and (token in ALLERGEN_ITSELF or "_" in token)):
                found.update(meaning)
            continue
        if token in AFTER_CUES and run:
            is_allergy = token.startswith(("allerg", "intoler"))
            for earlier in run:
                if is_allergy or earlier in ALLERGEN_ITSELF or "_" in earlier:
                    found.update(_meaning(earlier))
        if token in ALLERGY_CUES:
            cue, run = "allergy", []
        elif token in AVOID_CUES:
            # "No, egg fried rice" is an answer followed by a dish.
            cue = None if i + 1 < len(tokens) and tokens[i + 1] in {",", "."} else "avoid"
            run = []
        elif token not in JOINING:
            cue, run = None, []
    return sorted(found)


DIET_WORD = r"(?P<diet>vegetarian|veg|jain|eggetarian)s?"
SORT_OF = r"(?:an?\s+|pure\s+|strict\s+|strictly\s+)*"
DIETS = (
    # "I'm a pure vegetarian"
    re.compile(rf"\b(?:i am|i'm|im|we are|we're|i eat only|only|strictly)\s+{SORT_OF}{DIET_WORD}\b"),
    # "a jain lunch"
    re.compile(rf"(?<!non )(?<!non-)\b{DIET_WORD}\s+(?:food|meal|dinner|lunch|breakfast|snack|dish|khana)"),
    # "vegetarian please"
    re.compile(rf"(?:^|[,.!]\s*){SORT_OF}{DIET_WORD}\s*(?:please|pls|only)?\s*(?:$|[,.!])"),
)


def read_diet(message: str) -> str | None:
    text = _clean(message)
    diets = [match["diet"] for pattern in DIETS for match in pattern.finditer(text)]
    return strictest(*("veg" if diet == "vegetarian" else diet for diet in diets)) if diets else None


def read_constraints(message: str) -> Constraints:
    limit = read_price_limit(message)
    return Constraints(
        allergens=read_allergens(message),
        diet=read_diet(message),
        price_limit=limit,
        removes_price_limit=limit is None and lifts_price_limit(message),
    )
