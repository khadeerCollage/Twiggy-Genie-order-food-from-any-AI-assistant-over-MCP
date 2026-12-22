"""The shape of the data that goes in and out of the web API."""

import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, AliasChoices, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

from app.services.normalise import Allergens, City, Diet, storable


def full_email(value: str) -> str:
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        raise ValueError("Enter a full email address, like name@example.com.")
    return value


def blank_is_missing(value):
    return None if isinstance(value, str) and not value.strip() else value


Storable = AfterValidator(storable)

# StringConstraints must come first: it trims the spaces before it checks the
# length. The other way round, a name of only spaces would be accepted.
Id = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100), Storable]
Email = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_lower=True, max_length=254),
    Storable,
    AfterValidator(full_email),
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80), Storable]
Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300), Storable]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000), Storable]
Budget = Annotated[int, Field(gt=0, le=100_000)]


class SignUp(BaseModel):
    email: Email
    password: Annotated[str, Field(min_length=8, max_length=128)]
    name: Name
    address: Address
    city: City
    diet: Diet
    allergens: Allergens = []
    budget: Budget | None = None


class LogIn(BaseModel):
    email: Email
    password: Annotated[str, Field(max_length=128)]


class ProfileUpdate(BaseModel):
    name: Name
    address: Address
    city: City
    diet: Diet
    allergens: Allergens
    budget: Budget | None


class Profile(ProfileUpdate):
    """What we send back. Listing the fields here keeps password_hash out."""

    model_config = ConfigDict(from_attributes=True)

    email: str | None


class EvalProfile(BaseModel):
    """Body of POST /api/eval/token. Only the diet is required."""

    diet: Diet
    allergens: Allergens = Field([], validation_alias=AliasChoices("allergens", "allergies"))
    # The sample ids in the dataset's README (R001, D0001) are in Bengaluru.
    city: Annotated[City | None, BeforeValidator(blank_is_missing)] = None
    budget: Budget | None = None


class ChatIn(BaseModel):
    message: Message


class TokenOut(BaseModel):
    token: str


# ---- Catalogue ----


class DishOut(BaseModel):
    dish_id: str
    name: str
    price: int = Field(description="Rupees")
    veg_type: str = Field(description="veg, egg or nonveg")
    jain_friendly: bool
    spice_level: int = Field(description="0 (none) to 5 (very hot)")
    allergens: list[str]
    rating: float
    eta_minutes: int = Field(description="Preparation plus travel")


class MenuDish(DishOut):
    allowed: bool
    blocked_reason: str | None


class RestaurantOut(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    description: str
    city: str
    rating: float
    price_band: int = Field(description="1 (cheap) to 4 (expensive)")
    is_open: bool
    open_hours: str


class RestaurantHit(RestaurantOut):
    dishes: list[DishOut] = Field(description="The best matching dishes this user can eat")


class SearchResult(BaseModel):
    restaurants: list[RestaurantHit]
    matching_dishes: int = Field(description="All safe matches, including any not shown")
    message: str = Field(description="What was found, or exactly why nothing was")
    warnings: list[str]


class MenuResult(BaseModel):
    restaurant: RestaurantOut
    dishes: list[MenuDish]
    warnings: list[str]


# ---- Cart and orders ----


class CartLine(BaseModel):
    dish_id: str
    name: str
    price: int
    spice_level: int = Field(description="0 (none) to 5 (very hot)")
    quantity: int
    line_total: int
    problem: str | None = Field(description="Why this dish must be removed, if it must")
    person: str | None = Field(description="Set if a friend added it in a group order")
    person_id: str | None


class CartOut(BaseModel):
    restaurant_id: str | None
    restaurant_name: str | None
    items: list[CartLine]
    item_count: int
    total: int = Field(description="Rupees. There are no extra fees")
    eta_minutes: int | None
    diet: str = Field(description="The diet being applied: the stricter of the profile and the chat")
    # Not "allergens": an AI read that as "this food contains peanut" and refused a safe dish.
    allergens_kept_out: list[str] = Field(
        description="The user's own allergies, not what the dishes contain. Their dishes are already checked"
    )
    warnings: list[str]


class AddItem(BaseModel):
    # A misspelt allergy field must be an error, not silently ignored.
    model_config = ConfigDict(extra="forbid")

    dish_id: Id
    quantity: int | None = None
    mode: Literal["add", "set"] = "add"
    replaces_dish_id: Id | None = None
    start_new_cart: bool = False
    avoid_allergens: Allergens = []
    diet: Diet | None = None


class PreviewIn(BaseModel):
    max_total: int | None = None


class PreviewOut(BaseModel):
    confirmation_id: str = Field(description="Give this to place_order after the user says yes")
    expires_at: datetime
    cart: CartOut
    deliver_to: str
    requires_second_confirmation: bool
    reasons: list[str] = Field(description="Why a second confirmation is needed")
    message: str


class PlaceIn(BaseModel):
    confirmation_id: Id


class OrderItemOut(BaseModel):
    dish_id: str
    name: str
    price: int
    quantity: int


class OrderOut(BaseModel):
    order_id: int
    status: str
    restaurant_name: str
    items: list[OrderItemOut]
    total: int
    deliver_to: str
    placed_at: datetime
    eta_minutes: int
    can_cancel: bool
    cancellable_until: datetime


class PlaceOut(BaseModel):
    order_placed: bool = Field(description="True only if the order now exists")
    status: Literal["placed", "needs_second_confirmation"]
    order: OrderOut | None
    confirmation_id: str | None = Field(description="Only for a second confirmation: the new id to use")
    reasons: list[str]
    message: str


# ---- Suggestions ----


class Suggestion(DishOut):
    restaurant_name: str
    times_ordered: int


class Suggestions(BaseModel):
    meal: str = Field(description="breakfast, lunch, evening snacks, dinner or late night")
    usual: list[Suggestion]
    popular: list[Suggestion]


# ---- Group orders ----


class GroupCode(BaseModel):
    code: str | None


class Friend(BaseModel):
    """Someone with the link. They have no account, so they say who they are each time."""

    person_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]{16,64}$")]  # made up by their browser
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30), Storable]
    diet: Diet
    allergens: Allergens = []


class FriendItem(BaseModel):
    friend: Friend
    dish_id: Id
    quantity: Annotated[int, Field(ge=0, le=10)]


class GroupMenu(BaseModel):
    host_name: str
    restaurant: RestaurantOut
    dishes: list[MenuDish]
    mine: dict[str, int] = Field(description="dish_id and quantity of what this friend added")
    warnings: list[str]
