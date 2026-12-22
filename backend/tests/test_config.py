"""Settings that a deploy depends on. _env_file=None: the developer's own .env must not change the result."""

import pytest

from app.config import Settings

NAMES = ("PORT", "PUBLIC_URL", "MCP_INTERNAL_URL", "RENDER_EXTERNAL_URL")


@pytest.fixture
def load(monkeypatch):
    def make(**env):
        for name in NAMES:
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return Settings(_env_file=None)
    return make


def test_addresses_follow_the_port(load):
    assert (load().mcp_internal_url, load().public_url) == ("http://localhost:8000/mcp", "http://localhost:8000")
    assert load(PORT="10000").mcp_internal_url == "http://localhost:10000/mcp"
    assert load(PORT="10000", MCP_INTERNAL_URL="", PUBLIC_URL="").mcp_internal_url == "http://localhost:10000/mcp"


def test_the_public_url_comes_from_render_unless_it_is_set(load):
    render = "https://twiggy-genie.onrender.com"
    settings = load(PORT="10000", RENDER_EXTERNAL_URL=render)
    assert settings.public_url == render and settings.mcp_internal_url == "http://localhost:10000/mcp"
    assert load(RENDER_EXTERNAL_URL=render, PUBLIC_URL="https://example.com/").public_url == "https://example.com"
    assert load(MCP_INTERNAL_URL="http://mcp:9/mcp").mcp_internal_url == "http://mcp:9/mcp"
