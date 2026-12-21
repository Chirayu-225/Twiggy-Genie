"""The built UI is served on the same origin without shadowing the API. No real build needed:
a temporary folder stands in for frontend/out."""

from pathlib import Path

import pytest

from app.config import settings
from app.static_ui import resolve


@pytest.fixture
def dist(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<html>home page</html>")
    (tmp_path / "chat.html").write_text("<html>chat page</html>")
    (tmp_path / "404.html").write_text("<html>not found page</html>")
    static = tmp_path / "_next" / "static" / "chunks"
    static.mkdir(parents=True)
    (static / "app-123.js").write_text("console.log('ui')")
    (tmp_path.parent / "secret.txt").write_text("outside")
    monkeypatch.setattr(settings, "frontend_dist", tmp_path)
    return tmp_path


def test_pages_and_assets_are_served(client, dist):
    assert client.get("/").text == "<html>home page</html>"
    chat = client.get("/chat", params={"c": "12"})
    assert chat.status_code == 200 and chat.text == "<html>chat page</html>"
    assert chat.headers["cache-control"] == "no-cache"
    asset = client.get("/_next/static/chunks/app-123.js")
    assert asset.status_code == 200 and "javascript" in asset.headers["content-type"]
    assert "immutable" in asset.headers["cache-control"]
    assert client.head("/chat").status_code == 200


def test_unknown_ui_route_gets_index_html(client, dist):
    response = client.get("/some/ui/route")
    assert response.status_code == 200 and response.text == "<html>home page</html>"


def test_missing_asset_and_traversal_are_404(client, dist):
    assert client.get("/_next/static/chunks/missing.js").status_code == 404
    assert client.get("/../secret.txt").status_code == 404
    assert client.get("/%2e%2e/secret.txt").status_code == 404


def test_api_mcp_health_and_docs_are_not_shadowed(client, dist):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/api/me").status_code == 401  # a real API route, not a page
    assert client.post("/mcp", json={}).status_code == 401
    docs = client.get("/docs")
    assert docs.status_code == 200 and "swagger" in docs.text.lower()
    assert client.get("/openapi.json").json()["info"]["title"] == "Twiggy Genie"


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/does-not-exist"), ("POST", "/api/does-not-exist"), ("GET", "/api"),
    ("GET", "/mcp/extra"), ("GET", "/health/extra"), ("DELETE", "/chat"),
])
def test_missing_api_paths_get_the_api_404_not_a_page(client, dist, method, path):
    response = client.request(method, path)
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


def test_no_build_means_plain_404(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "frontend_dist", tmp_path / "missing")
    assert client.get("/").status_code == 404
    assert client.get("/health").status_code == 200


def test_resolve_never_leaves_the_build_folder(dist):
    assert resolve(dist, "/../secret.txt") is None
    assert resolve(dist, "/_next/../../secret.txt") is None
    assert resolve(dist, "/chat") == (dist / "chat.html").resolve()


def test_a_folder_without_index_html_serves_nothing(client, monkeypatch):
    monkeypatch.setattr(settings, "frontend_dist", Path("."))  # e.g. FRONTEND_DIST set to ""
    assert client.get("/app/config.py").status_code == 404
    assert client.get("/pyproject.toml").status_code == 404
