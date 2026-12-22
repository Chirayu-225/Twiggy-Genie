"""The tool definitions Genie sends to the LLM: shorter, but the same tools. No database."""

import asyncio
import json

import pytest

from app.agent.prompt import SYSTEM_PROMPT
from app.agent.tools import LLM_DESCRIPTIONS, clean_schema, to_openai_tool
from app.mcp_server import mcp

MCP_TOOLS = asyncio.run(mcp.list_tools())


def shape(schema: dict) -> dict:
    """Names, types, enums, ranges and required fields: what must not change."""
    if "properties" in schema:
        return {"required": sorted(schema.get("required", [])),
                "properties": {k: shape(v) for k, v in schema["properties"].items()}}
    out = {k: schema[k] for k in ("type", "enum", "minimum", "maximum") if k in schema}
    if "items" in schema:
        out["items"] = shape(schema["items"])
    return out


def test_every_tool_has_a_short_description():
    assert set(LLM_DESCRIPTIONS) == {t.name for t in MCP_TOOLS}


@pytest.mark.parametrize("tool", MCP_TOOLS, ids=lambda t: t.name)
def test_compact_keeps_names_types_and_required_fields(tool):
    compact, full = to_openai_tool(tool), to_openai_tool(tool, compact=False)
    assert compact["function"]["name"] == tool.name
    assert shape(compact["function"]["parameters"]) == shape(full["function"]["parameters"])
    assert shape(compact["function"]["parameters"]) == shape(clean_schema(tool.input_schema, compact=False))
    assert len(json.dumps(compact)) <= len(json.dumps(full))


def test_compact_is_much_smaller():
    full = len(json.dumps([to_openai_tool(t, compact=False) for t in MCP_TOOLS]))
    compact = len(json.dumps([to_openai_tool(t) for t in MCP_TOOLS]))
    assert compact < 0.65 * full


def test_the_mcp_server_still_publishes_the_full_descriptions():
    published = {t.name: t for t in MCP_TOOLS}
    assert "explicit yes before place_order" in published["preview_order"].description
    assert "EXTRA_CONFIRMATION_REQUIRED" in published["place_order"].description
    assert "maxLength" in json.dumps(published["add_to_cart"].input_schema)
    assert published["search_restaurants"].input_schema["properties"]["max_price"]["anyOf"]


def test_error_guidance_moved_to_the_prompt_once():
    for code in ("ALLERGEN_CONFLICT", "DIFFERENT_RESTAURANT", "CART_CHANGED", "EXTRA_CONFIRMATION_REQUIRED"):
        assert code in SYSTEM_PROMPT
    assert len(SYSTEM_PROMPT.split()) < 450


def test_prompt_explains_empty_searches_from_the_hint():
    assert "no_results_hint.reason" in SYSTEM_PROMPT and "unavailable" in SYSTEM_PROMPT
    assert "no_results_hint" in LLM_DESCRIPTIONS["search_restaurants"]


def test_prompt_says_which_option_was_chosen_and_keeps_one_question_rule():
    assert "best match" in SYSTEM_PROMPT and "up to two alternatives" in SYSTEM_PROMPT
    assert "exactly ONE short question" in SYSTEM_PROMPT
    assert len(SYSTEM_PROMPT.split()) < 442  # margin under the 450 limit, for the profile values
