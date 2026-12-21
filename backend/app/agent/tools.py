"""The agent's tools: the 11 MCP tools, reached through the SDK client over HTTP with the user's
own bearer token. The agent never calls the service functions directly."""

import json
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

# Kept from a JSON schema when it is sent to an LLM. Gemini's OpenAI-compatible API accepts only a
# subset of JSON schema, so refs are inlined, "X or null" becomes X, and other keys are dropped.
KEEP = {"type", "description", "properties", "required", "enum", "items", "minimum", "maximum", "minLength", "maxLength"}

_tool_cache: list[dict[str, Any]] | None = None


def clean_schema(schema: dict[str, Any], defs: dict[str, Any] | None = None) -> dict[str, Any]:
    defs = defs if defs is not None else schema.get("$defs", {})
    if "$ref" in schema:
        return clean_schema(defs[schema["$ref"].split("/")[-1]], defs)
    if "anyOf" in schema:
        options = [o for o in schema["anyOf"] if o.get("type") != "null"]
        if len(options) == 1:
            merged = clean_schema(options[0], defs)
            if "description" in schema:
                merged["description"] = schema["description"]
            return merged
    result: dict[str, Any] = {}
    for key, value in schema.items():
        if key not in KEEP:
            continue
        if key == "properties":
            result[key] = {name: clean_schema(prop, defs) for name, prop in value.items()}
        elif key == "items":
            result[key] = clean_schema(value, defs)
        else:
            result[key] = value
    if result.get("type") == "object":
        result.setdefault("properties", {})
    return result


def to_openai_tool(tool: Any) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": clean_schema(tool.input_schema),
        },
    }


@dataclass
class ToolOutcome:
    is_error: bool
    data: dict[str, Any]  # structured result, or the error JSON {"code", "message", ...}

    @property
    def code(self) -> str | None:
        return self.data.get("code") if self.is_error else None


class MCPToolbox:
    """One MCP client session for one chat turn."""

    def __init__(self, url: str, token: str) -> None:
        self.url = url
        self.token = token
        self._stack = AsyncExitStack()
        self._client: Client | None = None

    async def __aenter__(self) -> "MCPToolbox":
        http = await self._stack.enter_async_context(
            httpx2.AsyncClient(headers={"Authorization": f"Bearer {self.token}"}, timeout=60)
        )
        self._client = await self._stack.enter_async_context(
            Client(streamable_http_client(self.url, http_client=http))
        )
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._stack.aclose()

    async def openai_tools(self) -> list[dict[str, Any]]:
        """Tool list in OpenAI format. The tools never change while the app runs, so it is cached."""
        global _tool_cache
        if _tool_cache is None:
            _tool_cache = [to_openai_tool(t) for t in (await self._client.list_tools()).tools]
        return _tool_cache

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        result = await self._client.call_tool(name, arguments)
        if not result.is_error:
            return ToolOutcome(False, result.structured_content or {})
        text = result.content[0].text if result.content else ""
        try:
            data = json.loads(text)
        except ValueError:
            data = {"code": "TOOL_ERROR", "message": text[:500]}
        if not isinstance(data, dict) or "code" not in data:
            data = {"code": "TOOL_ERROR", "message": str(data)[:500]}
        return ToolOutcome(True, data)
