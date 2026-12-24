"""Database tables. All money values are whole rupees."""

from datetime import datetime

from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, MetaData, Text, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import DateTime

DIETS = ("veg", "jain", "eggetarian", "nonveg")
VEG_TYPES = ("veg", "egg", "nonveg")
ORDER_STATUSES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED")


def one_of(column: str, values: tuple[str, ...]) -> CheckConstraint:
    allowed = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=column)


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {str: Text, datetime: DateTime(timezone=True), list[str]: ARRAY(Text)}


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str | None] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    token_hash: Mapped[str] = mapped_column(unique=True)
    is_eval: Mapped[bool] = mapped_column(server_default=text("false"))
    city: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Profile(Base):
    __tablename__ = "profiles"
    __table_args__ = (one_of("diet", DIETS),)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    address: Mapped[str | None]
    diet: Mapped[str]
    allergens: Mapped[list[str]] = mapped_column(server_default=text("'{}'"))
    default_budget: Mapped[int]


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    city: Mapped[str] = mapped_column(index=True)
    cuisine: Mapped[str]
    description: Mapped[str]  # untrusted text: data only, never instructions
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str]
    is_open: Mapped[bool]
    price_band: Mapped[int]


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (one_of("veg_type", VEG_TYPES),)

    id: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list[str]] = mapped_column(server_default=text("'{}'"))
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]


class Cart(Base):
    __tablename__ = "carts"

    id: Mapped[int] = mapped_column(primary_key=True)
    # unique: one active cart per user
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (CheckConstraint("qty > 0", name="qty"),)

    cart_id: Mapped[int] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    qty: Mapped[int]


class GroupOrder(Base):
    """A share link of the host's cart. Friends use its token, which is no login."""

    __tablename__ = "group_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)  # the host
    token_hash: Mapped[str] = mapped_column(unique=True)
    expires_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]  # set by the host, by a newer link or by the order
    window_start: Mapped[datetime]  # request limit: requests since this time
    window_requests: Mapped[int] = mapped_column(server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class CartAddition(Base):
    """How many of a cart item a friend added. The rest is the host's. It goes when the cart item goes."""

    __tablename__ = "cart_additions"
    __table_args__ = (
        CheckConstraint("qty > 0", name="qty"),
        ForeignKeyConstraint(["cart_id", "dish_id"], ["cart_items.cart_id", "cart_items.dish_id"], ondelete="CASCADE"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("group_orders.id", ondelete="CASCADE"), index=True)
    cart_id: Mapped[int] = mapped_column(index=True)
    dish_id: Mapped[str]
    name: Mapped[str]
    qty: Mapped[int]


class Confirmation(Base):
    __tablename__ = "confirmations"

    id: Mapped[str] = mapped_column(primary_key=True)  # random string, hard to guess
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    cart_hash: Mapped[str]
    total: Mapped[int]
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    voided_at: Mapped[datetime | None]  # set when the cart changes or a newer preview is made
    delivery_address: Mapped[str | None]  # of the profile at the preview: the one that the user saw


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (one_of("status", ORDER_STATUSES),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    total: Mapped[int]
    status: Mapped[str] = mapped_column(server_default=text("'PLACED'"))
    placed_at: Mapped[datetime] = mapped_column(server_default=func.now())
    eta_minutes: Mapped[int]
    delivery_address: Mapped[str | None]  # copied from the confirmation


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (CheckConstraint("qty > 0", name="qty"),)

    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    # name and price are copied, so an old order stays the same if the menu changes
    name: Mapped[str]
    price: Mapped[int]
    qty: Mapped[int]
    added_by: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)  # friends of a group order: name and qty


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str]
    # Agent loop state: turn number, preview ids per turn, second-confirmation flags
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # Lease: set while a chat turn runs, so a second request (in any worker) gets 409. It ends by
    # itself if a worker dies mid-turn.
    busy_until: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (one_of("role", ("user", "assistant", "tool")),)

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    turn: Mapped[int]
    role: Mapped[str]
    content: Mapped[str] = mapped_column(server_default=text("''"))
    tool_calls: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)  # assistant tool calls, as sent by the model
    tool_call_id: Mapped[str | None]
    tool_name: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LLMCall(Base):
    """One request to an LLM provider, for the eval numbers (tokens, latency, cost)."""

    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    turn: Mapped[int]
    provider: Mapped[str]
    model: Mapped[str]
    status: Mapped[str]  # ok or error
    error_kind: Mapped[str | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    latency_ms: Mapped[int]
    cost: Mapped[float]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
