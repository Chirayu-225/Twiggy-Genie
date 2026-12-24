"""Chat storage. Every function opens its own session and filters by the user id.
The agent loop calls these on a worker thread, so the event loop never waits on the database."""

import json
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select, update

from app.agent.llm import CallRecord
from app.db import SessionLocal
from app.errors import CommerceError
from app.models import ChatMessage, Conversation, Dish, LLMCall, Order, OrderItem, Profile, Restaurant, User

HISTORY_LIMIT = 40  # messages sent back to the model
PAST_ORDERS = 5  # for "my usual"
LEASE = timedelta(seconds=180)  # renewed before every LLM call of a turn


def not_found(conversation_id: int) -> CommerceError:
    return CommerceError(404, "CONVERSATION_NOT_FOUND", f"No conversation {conversation_id} for this user")


def busy(conversation_id: int) -> CommerceError:
    return CommerceError(409, "CONVERSATION_BUSY",
                         f"Conversation {conversation_id} is still answering another message. Try again when it ends.")


def open_conversation(user_id: int, conversation_id: int | None, first_message: str) -> tuple[int, dict[str, Any]]:
    """Create or reopen a conversation and take its lease in one statement. 404 if not the user's,
    409 if a turn is already running (in this worker or another one)."""
    with SessionLocal() as session, session.begin():
        if conversation_id is None:
            conversation = Conversation(user_id=user_id, title=first_message.strip()[:60] or "Chat", state={},
                                        busy_until=func.now() + LEASE)
            session.add(conversation)
            session.flush()
            return conversation.id, {}
        row = session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id, Conversation.user_id == user_id,
                   or_(Conversation.busy_until.is_(None), Conversation.busy_until < func.now()))
            .values(busy_until=func.now() + LEASE, updated_at=func.now())
            .returning(Conversation.id, Conversation.state)
        ).first()
        if row is None:
            owned = session.scalar(select(Conversation.id).where(Conversation.id == conversation_id,
                                                                 Conversation.user_id == user_id))
            raise busy(conversation_id) if owned else not_found(conversation_id)
        return row.id, dict(row.state or {})


def renew_lease(conversation_id: int) -> None:
    with SessionLocal() as session, session.begin():
        session.execute(update(Conversation).where(Conversation.id == conversation_id)
                        .values(busy_until=func.now() + LEASE))


def release_lease(conversation_id: int) -> None:
    with SessionLocal() as session, session.begin():
        session.execute(update(Conversation).where(Conversation.id == conversation_id).values(busy_until=None))


def list_conversations(user_id: int, limit: int, offset: int) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.execute(
            select(Conversation.id, Conversation.title, Conversation.updated_at)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .limit(limit).offset(offset)
        )
        return [{"id": r.id, "title": r.title, "updated_at": r.updated_at} for r in rows]


def delete_conversation(user_id: int, conversation_id: int) -> None:
    """Delete one of the user's conversations (messages and LLM call records go with it)."""
    with SessionLocal() as session, session.begin():
        deleted = session.execute(
            delete(Conversation)
            .where(Conversation.id == conversation_id, Conversation.user_id == user_id,
                   or_(Conversation.busy_until.is_(None), Conversation.busy_until < func.now()))
        ).rowcount
        if not deleted:
            owned = session.scalar(select(Conversation.id).where(Conversation.id == conversation_id,
                                                                 Conversation.user_id == user_id))
            raise busy(conversation_id) if owned else not_found(conversation_id)


def load_profile(user_id: int) -> dict[str, Any]:
    with SessionLocal() as session:
        user = session.get(User, user_id)
        profile = session.scalar(select(Profile).where(Profile.user_id == user_id))
        return {"diet": profile.diet, "allergens": list(profile.allergens), "city": user.city, "budget": profile.default_budget}


def past_orders(user_id: int) -> list[dict[str, Any]]:
    """The user's last orders that were not cancelled, newest first, for "my usual". Only what a new order
    needs: no prices, no address and no names of friends."""
    with SessionLocal() as session:
        orders = session.execute(
            select(Order.id, Order.restaurant_id, Restaurant.name)
            .join(Restaurant, Restaurant.id == Order.restaurant_id)
            .where(Order.user_id == user_id, Order.status != "CANCELLED")
            .order_by(Order.placed_at.desc(), Order.id.desc()).limit(PAST_ORDERS)
        ).all()
        items = session.execute(
            select(OrderItem.order_id, OrderItem.dish_id, OrderItem.name, OrderItem.qty)
            .where(OrderItem.order_id.in_([order.id for order in orders])).order_by(OrderItem.dish_id)
        ).all()
    return [
        {"restaurant": order.name, "restaurant_id": order.restaurant_id,
         "dishes": [{"dish_id": i.dish_id, "name": i.name, "qty": i.qty} for i in items if i.order_id == order.id]}
        for order in orders
    ]


_dish_names: dict[str, str] = {}


def dish_names() -> dict[str, str]:
    """Dish id -> name. The menus do not change while the app runs, so this is read once."""
    if not _dish_names:
        with SessionLocal() as session:
            _dish_names.update({dish_id: name for dish_id, name in session.execute(select(Dish.id, Dish.name))})
    return _dish_names


def load_history(conversation_id: int) -> list[ChatMessage]:
    """The last messages, starting at a user message so tool calls and results stay paired."""
    with SessionLocal() as session:
        rows = list(session.scalars(
            select(ChatMessage).where(ChatMessage.conversation_id == conversation_id)
            .order_by(ChatMessage.id.desc()).limit(HISTORY_LIMIT)
        ))[::-1]
    while rows and rows[0].role != "user":
        rows.pop(0)
    return rows


def add_message(conversation_id: int, turn: int, role: str, content: str = "", *, tool_calls: list | None = None,
                tool_call_id: str | None = None, tool_name: str | None = None) -> None:
    with SessionLocal() as session, session.begin():
        session.add(ChatMessage(conversation_id=conversation_id, turn=turn, role=role, content=content,
                                tool_calls=tool_calls, tool_call_id=tool_call_id, tool_name=tool_name))


def add_llm_call(conversation_id: int, turn: int, record: CallRecord) -> None:
    with SessionLocal() as session, session.begin():
        session.add(LLMCall(conversation_id=conversation_id, turn=turn, provider=record.provider, model=record.model,
                            status=record.status, error_kind=record.error_kind, input_tokens=record.input_tokens,
                            output_tokens=record.output_tokens, latency_ms=record.latency_ms, cost=record.cost))


def save_state(conversation_id: int, state: dict[str, Any]) -> None:
    with SessionLocal() as session, session.begin():
        session.execute(
            update(Conversation).where(Conversation.id == conversation_id).values(state=state, updated_at=func.now())
        )


def _message_out(m: ChatMessage) -> dict[str, Any]:
    out = {"role": m.role, "turn": m.turn, "content": m.content, "tool_calls": m.tool_calls,
           "tool_name": m.tool_name, "tool_call_id": m.tool_call_id, "created_at": m.created_at}
    if m.role == "tool":
        from app.agent.loop import summarize  # here, because the loop imports this module
        from app.agent.tools import ToolOutcome

        try:
            data = json.loads(m.content)
        except ValueError:
            data = {}
        is_error = isinstance(data, dict) and "code" in data and "message" in data
        outcome = ToolOutcome(is_error, data if isinstance(data, dict) else {})
        out |= {"summary": summarize(m.tool_name or "", outcome), "is_error": is_error, "code": outcome.code}
    return out


def read_conversation(user_id: int, conversation_id: int) -> dict[str, Any]:
    with SessionLocal() as session:
        conversation = session.scalar(
            select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user_id)
        )
        if conversation is None:
            raise not_found(conversation_id)
        messages = session.scalars(
            select(ChatMessage).where(ChatMessage.conversation_id == conversation.id).order_by(ChatMessage.id)
        )
        return {
            "id": conversation.id,
            "title": conversation.title,
            "created_at": conversation.created_at,
            "messages": [_message_out(m) for m in messages],
        }
