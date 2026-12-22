"""The food safety rules. Everything here is plain code, with no AI and no database.

`problems_with` is called when a dish is added, again at the preview and again
when the order is placed. A prompt can be talked out of a rule; this can't.
"""

from dataclasses import dataclass

from app.models import Cart, Dish, Restaurant, User
from app.services.normalise import KNOWN_ALLERGENS, words_of

# Strictest first. When two diets apply, the stricter one wins.
DIET_ORDER = ("jain", "veg", "eggetarian", "nonveg")

ALLOWED_VEG_TYPES = {
    "jain": {"veg"},  # and the dish must be marked Jain-friendly
    "veg": {"veg"},
    "eggetarian": {"veg", "egg"},
    "nonveg": {"veg", "egg", "nonveg"},
}


def strictest(*diets: str | None) -> str:
    return min((diet for diet in diets if diet), key=DIET_ORDER.index)


@dataclass(frozen=True)
class FoodRules:
    """What this user may eat right now, and where they are."""

    diet: str
    allergens: frozenset[str]
    city: str

    @classmethod
    def for_user(cls, user: User, cart: Cart, allergens: list[str] = (), diet: str | None = None) -> "FoodRules":
        """Profile + rules said in chat + rules in this request. Each can only add."""
        return cls(
            diet=strictest(user.diet, cart.extra_diet, diet),
            allergens=frozenset([*user.allergens, *cart.extra_allergens, *allergens]),
            city=user.city,
        )

    @property
    def warnings(self) -> list[str]:
        """Allergies the dataset has no label for. We must not pretend they are checked."""
        return [
            f"Our menus don't label '{allergen}'. We only block dishes with it in the name, "
            "so please check with the restaurant."
            for allergen in sorted(self.allergens - set(KNOWN_ALLERGENS))
        ]


def diet_problem(dish: Dish, rules: FoodRules) -> str | None:
    if dish.veg_type not in ALLOWED_VEG_TYPES[rules.diet]:
        kind = {"egg": "contains egg", "nonveg": "is non-vegetarian"}[dish.veg_type]
        return f"{dish.name} {kind}, which doesn't fit a {rules.diet} diet."
    if rules.diet == "jain" and not dish.jain_friendly:
        return f"{dish.name} is not Jain-friendly."
    return None


def allergen_problem(dish: Dish, rules: FoodRules) -> str | None:
    found = rules.allergens & set(dish.allergens)
    # For allergies without a label, the name is all we have: "fish" blocks "Fish Fry".
    name = set(words_of(dish.name))
    found |= {a for a in rules.allergens - set(KNOWN_ALLERGENS) if name & set(words_of(a))}
    if found:
        listed = ", ".join(sorted(found)).replace("_", " ")
        return f"{dish.name} contains {listed}, which you are allergic to."
    return None


def restaurant_problem(restaurant: Restaurant, rules: FoodRules) -> str | None:
    if restaurant.city != rules.city:
        return f"{restaurant.name} is in {restaurant.city} and can't deliver to {rules.city}."
    if not restaurant.is_open:
        return f"{restaurant.name} is closed and can't take orders."
    return None


def problems_with(dish: Dish, restaurant: Restaurant, rules: FoodRules) -> list[str]:
    """Every reason this user can't have this dish. An empty list means it is allowed."""
    checks = (
        restaurant_problem(restaurant, rules),
        diet_problem(dish, rules),
        allergen_problem(dish, rules),
    )
    return [problem for problem in checks if problem]
