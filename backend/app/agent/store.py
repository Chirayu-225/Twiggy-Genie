"""Chat storage. Every function opens its own session and filters by the user id.
The agent loop calls these on a worker thread, so the event loop never waits on the database."""

from typing import Any

from sqlalchemy import func, select, update

from app.agent.llm import CallRecord
from app.db import SessionLocal
from app.errors import CommerceError
from app.models import ChatMessage, Conversation, LLMCall, Profile, User

HISTORY_LIMIT = 40  # messages sent back to the model


def not_found(conversation_id: int) -> CommerceError:
    return CommerceError(404, "CONVERSATION_NOT_FOUND", f"No conversation {conversation_id} for this user")


def open_conversation(user_id: int, conversation_id: int | None, first_message: str) -> tuple[int, dict[str, Any]]:
    with SessionLocal() as session, session.begin():
        if conversation_id is None:
            conversation = Conversation(user_id=user_id, title=first_message.strip()[:60] or "Chat", state={})
            session.add(conversation)
            session.flush()
        else:
            conversation = session.scalar(
                select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user_id)
            )
            if conversation is None:
                raise not_found(conversation_id)
        return conversation.id, dict(conversation.state or {})


def load_profile(user_id: int) -> dict[str, Any]:
    with SessionLocal() as session:
        user = session.get(User, user_id)
        profile = session.scalar(select(Profile).where(Profile.user_id == user_id))
        return {"diet": profile.diet, "allergens": list(profile.allergens), "city": user.city, "budget": profile.default_budget}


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
            "messages": [
                {"role": m.role, "turn": m.turn, "content": m.content, "tool_calls": m.tool_calls,
                 "tool_name": m.tool_name, "created_at": m.created_at}
                for m in messages
            ],
        }
