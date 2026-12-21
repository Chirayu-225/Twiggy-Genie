"""Genie chat: a server-sent event stream per user message, and conversation history."""

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import anyio
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

from app.agent import store
from app.agent.llm import LLMRouter, get_llm_router
from app.agent.loop import Agent
from app.agent.prompt import build_system_prompt
from app.agent.tools import MCPToolbox
from app.auth import bearer, get_current_user
from app.config import settings
from app.models import User

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])


class ChatBody(BaseModel):
    conversation_id: int | None = Field(None, ge=1)
    message: str = Field(min_length=1, max_length=4000)


def bearer_token(credentials: HTTPAuthorizationCredentials = Depends(bearer)) -> str:
    return credentials.credentials  # already checked by get_current_user; passed on to the MCP server


def sse(kind: str, data: dict[str, Any]) -> str:
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


@router.post("")
async def chat(
    body: ChatBody,
    user: User = Depends(get_current_user),
    token: str = Depends(bearer_token),
    llm: LLMRouter = Depends(get_llm_router),
) -> StreamingResponse:
    # Checked before the stream starts, so a wrong conversation id gets a normal 404.
    conversation_id, state = await anyio.to_thread.run_sync(store.open_conversation, user.id, body.conversation_id, body.message)
    profile = await anyio.to_thread.run_sync(store.load_profile, user.id)
    system_prompt = build_system_prompt(**profile)

    async def events() -> AsyncIterator[str]:
        yield sse("start", {"conversation_id": conversation_id})
        try:
            async with MCPToolbox(settings.mcp_internal_url, token) as toolbox:
                agent = Agent(router=llm, toolbox=toolbox, conversation_id=conversation_id)
                async for item in agent.run(body.message, system_prompt, state):
                    yield sse(item["type"], item["data"])
        except Exception:
            logger.exception("chat turn failed")
            yield sse("error", {"code": "AGENT_ERROR", "message": "Something went wrong. Please try again."})
            yield sse("done", {"conversation_id": conversation_id})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: int, user: User = Depends(get_current_user)) -> dict[str, Any]:
    return await anyio.to_thread.run_sync(store.read_conversation, user.id, conversation_id)
