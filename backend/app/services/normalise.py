"""Turn what people type into the exact values our rules use.

A misspelt allergy must never be silently ignored, so this file is strict:
an unknown city or diet is an error, and an unknown allergy is kept, not dropped.
"""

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
    "dairy": "dairy milk lactose cheese butter ghee curd cream paneer yogurt yoghurt whey casein",
    "egg": "egg",
    "gluten": "gluten wheat maida atta rava semolina barley rye celiac coeliac",
    "peanut": "peanut groundnut",
    "shellfish": "shellfish prawn shrimp crab lobster",
    "soy": "soy soya soybean tofu",
    "tree_nut": "almond cashew walnut pistachio hazelnut pecan badam kaju",
}
WORD_TO_ALLERGENS = {word: [allergen] for allergen, words in ALLERGEN_WORDS.items() for word in words.split()}
WORD_TO_ALLERGENS["nut"] = ["peanut", "tree_nut"]
# The dataset has no "fish" label, so "fish" stays as an unverified allergy.
WORD_TO_ALLERGENS["seafood"] = ["shellfish", "fish"]

PHRASES = {"tree nut": "tree_nut", "ground nut": "peanut", "shell fish": "shellfish", "soya bean": "soy"}
FILLER = set("a all allergic allergies allergy am any free i intolerance intolerant n na nil no none nothing to without".split())


def words_of(text: str) -> list[str]:
    """Lowercase, drop punctuation and make each word singular."""
    text = text.lower()
    for mark in "_-/.()'\"!":
        text = text.replace(mark, " ")
    return [_singular(word) for word in text.split()]


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def normalise_city(value: str) -> str:
    key = " ".join(str(value).lower().split())
    for city in CITY_CENTRES:
        if key == city.lower():
            return city
    if key in CITY_ALIASES:
        return CITY_ALIASES[key]
    raise ValueError(f"We don't deliver in '{value}'. Cities: {', '.join(CITY_CENTRES)}.")


def normalise_diet(value: str) -> str:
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
    """Accepts a list, "peanut, milk" or nothing. Returns sorted names, no repeats."""
    if value is None:
        return []
    if isinstance(value, str):
        value = value.replace(";", ",").split(",")
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError("Allergens must be a list of words, for example ['peanut', 'dairy'].")
    return sorted({allergen for item in value for allergen in _one_allergen(item)})


# Types for request models: the value is cleaned before our code sees it.
City = Annotated[str, BeforeValidator(normalise_city)]
Diet = Annotated[str, BeforeValidator(normalise_diet)]
Allergens = Annotated[list[str], BeforeValidator(normalise_allergens)]
