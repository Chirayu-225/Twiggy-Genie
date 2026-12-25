"""Genie chat: a server-sent event stream per user message, and conversation history.

No route here uses Depends(get_session) or Depends(get_current_user): their connection would stay in use until
the answer ends, while the tool calls of the same chat need more of the 7. Each store function opens its own
short session instead.
"""

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import anyio
from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

from app.agent import busy, store
from app.agent.llm import LLMRouter, get_llm_router
from app.agent.loop import Agent
from app.agent.prompt import build_system_prompt
from app.agent.tools import MCPToolbox
from app.auth import bearer, get_current_user_id
from app.config import settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])


class ChatBody(BaseModel):
    conversation_id: int | None = Field(None, ge=1)
    message: str = Field(min_length=1, max_length=4000)


def bearer_token(credentials: HTTPAuthorizationCredentials = Depends(bearer)) -> str:
    return credentials.credentials  # already checked by get_current_user_id; passed on to the MCP server


def sse(kind: str, data: dict[str, Any]) -> str:
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


@router.post("")
async def chat(
    body: ChatBody,
    user_id: int = Depends(get_current_user_id),
    token: str = Depends(bearer_token),
    llm: LLMRouter = Depends(get_llm_router),
) -> StreamingResponse:
    # 404 and 409 are checked before the stream starts, so they are normal JSON errors.
    # Two guards: an in-process set (fast, this worker) and the database lease (all workers).
    ttl = store.LEASE.total_seconds()
    if body.conversation_id is not None and not busy.try_acquire(body.conversation_id, ttl):
        raise store.busy(body.conversation_id)
    leased: int | None = None  # the conversation whose lease this request holds
    try:
        conversation_id, state = await anyio.to_thread.run_sync(
            store.open_conversation, user_id, body.conversation_id, body.message
        )
        leased = conversation_id
        if body.conversation_id is None:
            busy.try_acquire(conversation_id, ttl)
        profile = await anyio.to_thread.run_sync(store.load_profile, user_id)
        names = await anyio.to_thread.run_sync(store.dish_names)
        past = await anyio.to_thread.run_sync(store.past_orders, user_id)
    except Exception:
        # Release only what this request took. A 409 from the database means another worker holds it.
        if body.conversation_id is not None:
            busy.release(body.conversation_id)
        if leased is not None:
            await anyio.to_thread.run_sync(store.release_lease, leased)
            busy.release(leased)
        raise
    system_prompt = build_system_prompt(**profile, past_orders=past)

    async def events() -> AsyncIterator[str]:
        try:
            yield sse("start", {"conversation_id": conversation_id})
            try:
                async with MCPToolbox(settings.mcp_internal_url, token) as toolbox:
                    agent = Agent(router=llm, toolbox=toolbox, conversation_id=conversation_id,
                                  budget=profile["budget"], dish_names=names)
                    async for item in agent.run(body.message, system_prompt, state):
                        yield sse(item["type"], item["data"])
            except Exception:
                logger.exception("chat turn failed")
                yield sse("error", {"code": "AGENT_ERROR", "message": "Something went wrong. Please try again."})
                yield sse("done", {"conversation_id": conversation_id})
        finally:
            # Also runs when the client disconnects; shielded so the release is not cancelled.
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(store.release_lease, conversation_id)
                busy.release(conversation_id)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/conversations")
async def list_conversations(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user_id: int = Depends(get_current_user_id),
) -> list[dict[str, Any]]:
    """The user's conversations, newest first."""
    return await anyio.to_thread.run_sync(store.list_conversations, user_id, limit, offset)


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: int, user_id: int = Depends(get_current_user_id)) -> Response:
    if busy.is_busy(conversation_id):
        raise store.busy(conversation_id)
    await anyio.to_thread.run_sync(store.delete_conversation, user_id, conversation_id)
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: int, user_id: int = Depends(get_current_user_id)) -> dict[str, Any]:
    return await anyio.to_thread.run_sync(store.read_conversation, user_id, conversation_id)
