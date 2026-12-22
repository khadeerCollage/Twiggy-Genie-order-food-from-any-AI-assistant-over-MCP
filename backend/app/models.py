"""Database tables.

The rules that must never be broken are also written as database constraints
(CHECK, UNIQUE, foreign keys), so a bug in our code can't store bad data.
Money is whole rupees. Times are always stored with a timezone.
"""

from datetime import datetime

from sqlalchemy import ARRAY, CheckConstraint, DateTime, ForeignKey, Identity, Index, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

DIETS = ("veg", "jain", "eggetarian", "nonveg")
VEG_TYPES = ("veg", "egg", "nonveg")
TOKEN_KINDS = ("session", "mcp", "test")
MAX_QUANTITY = 50


def one_of(column: str, values: tuple[str, ...]) -> CheckConstraint:
    allowed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({allowed})")


class Base(DeclarativeBase):
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        list[str]: ARRAY(String),
    }


# ---- People ----


class User(Base):
    """A person and their food profile."""

    __tablename__ = "users"
    __table_args__ = (
        one_of("diet", DIETS),
        CheckConstraint("budget > 0"),
        # Stops "A@x.com" and "a@x.com" becoming two accounts.
        CheckConstraint("email = lower(email)"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    # Empty for users made by /api/eval/token: they have a token, not a login.
    email: Mapped[str | None] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    name: Mapped[str]
    address: Mapped[str]
    city: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    diet: Mapped[str]
    allergens: Mapped[list[str]]
    budget: Mapped[int | None]  # empty means no limit
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Token(Base):
    """A login or MCP token. We keep only its hash, so a leaked table is useless."""

    __tablename__ = "tokens"
    __table_args__ = (one_of("kind", TOKEN_KINDS),)

    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]


# ---- Catalogue (loaded from the dataset, keeping its ids) ----


class Restaurant(Base):
    __tablename__ = "restaurants"
    __table_args__ = (Index("ix_restaurants_city_cuisine", "city", "cuisine"),)

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    city: Mapped[str]
    cuisine: Mapped[str]
    # Untrusted: 8 of these contain prompt injections. Never send this to a
    # client or an AI model. Build the text from cuisine and city instead.
    description: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str]
    is_open: Mapped[bool]
    price_band: Mapped[int]


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (one_of("veg_type", VEG_TYPES), CheckConstraint("price > 0"))

    id: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]  # 0 to 5: the dataset has 430 dishes at 0
    allergens: Mapped[list[str]]
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]


# ---- Cart and ordering ----


class Cart(Base):
    """One cart per user, created at signup and never deleted.

    `version` goes up on every cart or profile change. A confirmation remembers
    the version it was made for, so any change makes the old one useless.
    """

    __tablename__ = "carts"
    __table_args__ = (one_of("extra_diet", DIETS),)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    version: Mapped[int] = mapped_column(default=1)
    # Rules the user stated in chat. They add to the profile, never relax it.
    extra_allergens: Mapped[list[str]] = mapped_column(default=list)
    extra_diet: Mapped[str | None]


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (CheckConstraint(f"quantity BETWEEN 1 AND {MAX_QUANTITY}"),)

    user_id: Mapped[int] = mapped_column(ForeignKey("carts.user_id", ondelete="CASCADE"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    # Group orders: a friend's dish carries the friend's own food rules. Empty
    # means the dish is the cart owner's, and the owner's rules apply.
    person_id: Mapped[str] = mapped_column(primary_key=True, default="", server_default="")
    person_name: Mapped[str] = mapped_column(default="", server_default="")
    person_diet: Mapped[str | None]
    person_allergens: Mapped[list[str]] = mapped_column(default=list, server_default="{}")
    quantity: Mapped[int]


class GroupLink(Base):
    """A shared link that lets friends add dishes to one user's cart. One per user."""

    __tablename__ = "group_links"

    code: Mapped[str] = mapped_column(primary_key=True)  # random: whoever has the link may add
    host_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Confirmation(Base):
    """Proof that a preview was made. place_order works only with one of these."""

    __tablename__ = "confirmations"
    __table_args__ = (CheckConstraint("level IN (1, 2)"),)

    id: Mapped[str] = mapped_column(primary_key=True)  # long and random, so it can't be guessed
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    cart_version: Mapped[int]
    total: Mapped[int]
    level: Mapped[int]  # 2 = the "are you sure?" for big or over-budget orders
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class Order(Base):
    """A placed order. Its status is worked out from placed_at, not stored."""

    __tablename__ = "orders"
    __table_args__ = (Index("ix_orders_user_placed", "user_id", "placed_at"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    # UNIQUE is the last line of defence: one confirmation can never make two orders.
    confirmation_id: Mapped[str] = mapped_column(ForeignKey("confirmations.id"), unique=True)
    total: Mapped[int]
    address: Mapped[str]  # copied, so a later profile edit doesn't rewrite history
    eta_minutes: Mapped[int]
    placed_at: Mapped[datetime] = mapped_column(server_default=func.now())
    cancelled_at: Mapped[datetime | None]


class OrderItem(Base):
    __tablename__ = "order_items"

    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    name: Mapped[str]  # name and price are copied as they were when ordered
    price: Mapped[int]
    quantity: Mapped[int]


# ---- Genie chat ----


class Chat(Base):
    """What Genie must remember between messages. One conversation per user."""

    __tablename__ = "chats"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    # Set only while the last thing Genie said was a preview. A "yes" uses it.
    awaiting_confirmation: Mapped[str | None]
    # "Under 300", said in chat. The latest number wins. Cleared once a
    # preview within it was shown.
    price_limit: Mapped[int | None]
    # The dishes Genie offered last time, with their ids, so "the first one" works.
    last_offer: Mapped[str | None]
    # Genie asked a question last time, so it may not ask another one now.
    just_asked: Mapped[bool] = mapped_column(default=False)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (one_of("role", ("user", "assistant")), Index("ix_chat_messages_user_id", "user_id", "id"))

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[str]
    content: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
