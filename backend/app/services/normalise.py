"""Turn what people type into the exact values our rules use.

A misspelt allergy must never be silently ignored, so this file is strict:
an unknown city or diet is an error, and an unknown allergy is kept, not dropped.
"""

import re
from typing import Annotated

from pydantic import BeforeValidator

# City centres. We have no map service, so every address in a city counts as
# its centre when we work out delivery time.
CITY_CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "bombay": "Mumbai",
    "new delhi": "Delhi",
    "madras": "Chennai",
    "poona": "Pune",
}

DIET_ALIASES = {
    "veg": "veg",
    "vegetarian": "veg",
    "pure veg": "veg",
    "jain": "jain",
    "eggetarian": "eggetarian",
    "eggitarian": "eggetarian",
    "nonveg": "nonveg",
    "non veg": "nonveg",
    "non vegetarian": "nonveg",
    "nonvegetarian": "nonveg",
}

# The only allergens the dataset labels.
KNOWN_ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut")

ALLERGEN_WORDS = {
    "dairy": "dairy milk lactose cheese butter ghee curd cream paneer yogurt yoghurt whey casein buttermilk "
    "doodh dahi malai khoya mawa chaas lassi",
    "egg": "egg anda omelette omelet mayonnaise mayo",
    "gluten": "gluten wheat maida atta rava suji sooji semolina barley rye bread flour celiac coeliac",
    "peanut": "peanut groundnut moongphali mungfali palli",
    "shellfish": "shellfish crustacean prawn shrimp crab lobster jhinga mollusc mollusk squid clam oyster mussel",
    "soy": "soy soya soybean soyabean soja tofu edamame",
    "tree_nut": "treenut almond cashew cashewnut walnut pistachio pista hazelnut pecan macadamia badam kaju akhrot",
}
WORD_TO_ALLERGENS = {word: [allergen] for allergen, words in ALLERGEN_WORDS.items() for word in words.split()}
WORD_TO_ALLERGENS["nut"] = ["peanut", "tree_nut"]
# Real allergies that the dataset has no label for. They are kept under their own
# name, so the guardrails check dish names and the user gets a warning.
for word in "fish sesame mustard coconut corn mushroom onion garlic chicken mutton banana celery".split():
    WORD_TO_ALLERGENS[word] = [word]
WORD_TO_ALLERGENS["seafood"] = ["shellfish", "fish"]

PHRASES = {"tree nut": "tree_nut", "ground nut": "peanut", "shell fish": "shellfish", "soya bean": "soy"}
FILLER = set(
    "a all allergic allergies allergy am any applicable free have i intolerance intolerant known my n na nil no "
    "none nope not nothing to without".split()
)
# "peanut, dairy", "fish and shellfish", "milk/eggs": one entry can hold several.
SEPARATORS = re.compile(r"[,;|&+/\n]|\band\b|\bor\b", re.IGNORECASE)
MOST_ALLERGENS = 30
LONGEST_ALLERGEN = 200


def words_of(text: str) -> list[str]:
    """Lowercase, drop punctuation and make each word singular."""
    text = text.lower()
    for mark in "_-/.,:;?!()[]'\"’‘“”…&+*|":
        text = text.replace(mark, " ")
    return [_singular(word) for word in text.split()]


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("ie") and len(word) > 4:  # "brownie" like "brownies"
        return word[:-2] + "y"
    if word.endswith(("ches", "shes", "xes", "sses")) and len(word) > 4:  # "dishes" -> "dish"
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def storable(text: str) -> str:
    """Refuse characters that Postgres or a JSON answer can't hold. They would crash the request."""
    if "\x00" in text or any("\ud800" <= letter <= "\udfff" for letter in text):
        raise ValueError("This text contains a character we can't store.")
    return text


def normalise_city(value: str) -> str:
    storable(str(value))
    key = " ".join(str(value).lower().split())
    for city in CITY_CENTRES:
        if key == city.lower():
            return city
    if key in CITY_ALIASES:
        return CITY_ALIASES[key]
    raise ValueError(f"We don't deliver in '{value}'. Cities: {', '.join(CITY_CENTRES)}.")


def normalise_diet(value: str) -> str:
    storable(str(value))
    key = " ".join(str(value).lower().replace("-", " ").replace("_", " ").split())
    if key in DIET_ALIASES:
        return DIET_ALIASES[key]
    raise ValueError(f"Unknown diet '{value}'. Use veg, jain, eggetarian or nonveg.")


def _one_allergen(text: str) -> list[str]:
    phrase = f" {' '.join(words_of(text))} "
    found = []
    # Two-word names first, so "tree nut" isn't read as plain "nut".
    for name, allergen in PHRASES.items():
        if f" {name} " in phrase:
            found.append(allergen)
            phrase = phrase.replace(f" {name} ", " ")
    # Whole words only: "coconut" must not match "nut".
    for word in phrase.split():
        found += WORD_TO_ALLERGENS.get(word, [])
    if found:
        return found
    # Not one of the 7 labels. Keep it, so the guardrails can still check dish names.
    rest = " ".join(word for word in phrase.split() if word not in FILLER)
    return [rest] if rest else []


def normalise_allergens(value: list[str] | str | None) -> list[str]:
    """Accepts a list, "peanut, milk" or nothing. Returns sorted names, no repeats.

    Every entry is split, also inside a list. ["peanut, dairy"] once became just
    dairy, and a dish with peanuts was sold.
    """
    if value is None:
        return []
    entries = [value] if isinstance(value, str) else value
    if not isinstance(entries, list) or not all(isinstance(entry, str) for entry in entries):
        raise ValueError("Allergens must be a list of words, for example ['peanut', 'dairy'].")
    if len(entries) > MOST_ALLERGENS or any(len(entry) > LONGEST_ALLERGEN for entry in entries):
        raise ValueError(f"Too long. Send at most {MOST_ALLERGENS} allergens, each a word or two.")
    parts = [part for entry in entries for part in SEPARATORS.split(storable(entry))]
    return sorted({allergen for part in parts for allergen in _one_allergen(part)})


# Types for request models: the value is cleaned before our code sees it.
City = Annotated[str, BeforeValidator(normalise_city)]
Diet = Annotated[str, BeforeValidator(normalise_diet)]
Allergens = Annotated[list[str], BeforeValidator(normalise_allergens)]
