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
# String length limits are dropped too: the MCP server still checks them.
KEEP = {"type", "description", "properties", "required", "enum", "items", "minimum", "maximum"}
MAX_PARAM_NOTE = 40  # longer parameter descriptions are dropped; the tool description covers them

# Short descriptions for the LLM only. The MCP server keeps publishing its full descriptions,
# which carry the error-code guidance for outside agents. Genie gets that guidance once, in its
# system prompt, instead of in every tool on every call.
LLM_DESCRIPTIONS = {
    "search_restaurants": "Restaurants in the user's city (or `city`), best rated first. Closed ones have is_open "
                          "false. safe_dish_count = dishes safe for the user that pass the filters. Prices in rupees. "
                          "If count is 0, explain no_results_hint.reason.",
    "get_menu": "Dishes of one restaurant (id like R001). Offer only dishes with safe_for_user true, by dish id. The app sets max_eta.",
    "add_to_cart": "Add a dish by dish id (never a name), qty 1-20. Adds to any qty already in the cart.",
    "view_cart": "The cart: items with dish ids, and total.",
    "preview_order": "Check the cart and get a confirmation_id (10 min, single use). Show the summary and wait "
                     "for the user's yes. The user's screen shows the delivery address; you do not get it. The app sets max_eta.",
    "place_order": "Place the order with the confirmation_id from preview_order, only after the user said yes. "
                   "extra_confirm true only after a second yes, for a total above the budget or ₹2000.",
    "track_order": "Status and ETA of one of the user's orders.",
    "cancel_order": "Cancel an order while PLACED or ACCEPTED. Ask the user first.",
    "update_cart_item": "Set the qty (1-20) of a dish already in the cart. Then preview_order again.",
    "remove_from_cart": "Remove one dish from the cart. Then preview_order again.",
    "clear_cart": "Empty the cart. Ask the user first. Then preview_order again.",
}

_tool_cache: list[dict[str, Any]] | None = None


def clean_schema(schema: dict[str, Any], defs: dict[str, Any] | None = None, *, compact: bool = True) -> dict[str, Any]:
    defs = defs if defs is not None else schema.get("$defs", {})
    if "$ref" in schema:
        return clean_schema(defs[schema["$ref"].split("/")[-1]], defs, compact=compact)
    if "anyOf" in schema:
        options = [o for o in schema["anyOf"] if o.get("type") != "null"]
        if len(options) == 1:
            merged = clean_schema(options[0], defs, compact=compact)
            if "description" in schema and not (compact and len(schema["description"]) > MAX_PARAM_NOTE):
                merged["description"] = schema["description"]
            return merged
    result: dict[str, Any] = {}
    for key, value in schema.items():
        if key not in KEEP:
            continue
        if key == "properties":
            result[key] = {name: clean_schema(prop, defs, compact=compact) for name, prop in value.items()}
        elif key == "items":
            result[key] = clean_schema(value, defs, compact=compact)
        elif key == "description" and compact and len(value) > MAX_PARAM_NOTE:
            continue
        else:
            result[key] = value
    if result.get("type") == "object":
        result.setdefault("properties", {})
    return result


def to_openai_tool(tool: Any, *, compact: bool = True) -> dict[str, Any]:
    """An MCP tool in OpenAI format. compact=True (the default, for Genie) uses the short description
    and drops long parameter notes; names, types, enums, ranges and required fields stay the same."""
    description = LLM_DESCRIPTIONS.get(tool.name, tool.description or "") if compact else tool.description or ""
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": description,
            "parameters": clean_schema(tool.input_schema, compact=compact),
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
