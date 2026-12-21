"""Serves the built Next.js UI (a static export) on the same origin as the API.

It is the router's fallback: it runs only when no route matched. So /api, /mcp, /health,
/docs and /openapi.json are never shadowed, and an unknown /api path still gets the API's
JSON 404, not a page.
"""

from pathlib import Path

from starlette.responses import FileResponse, JSONResponse, Response
from starlette.types import Receive, Scope, Send

from app.config import settings

RESERVED = ("api", "mcp", "health", "docs", "redoc", "openapi.json")
NOT_FOUND = {"detail": "Not Found"}  # the same body FastAPI sends for an unknown route


def _is_reserved(path: str) -> bool:
    first = path.strip("/").split("/", 1)[0]
    return first in RESERVED


def resolve(dist: Path, path: str) -> Path | None:
    """The file to send for a URL path, or None. UI routes without a file get index.html."""
    root = dist.resolve()
    if not (root / "index.html").is_file():
        return None  # not a UI build (for example an empty FRONTEND_DIST, which means the current folder)
    relative = path.lstrip("/")
    candidate = (root / relative).resolve()
    if candidate != root and root not in candidate.parents:
        return None  # path traversal
    if candidate.is_file():
        return candidate
    if candidate.is_dir() and (candidate / "index.html").is_file():
        return candidate / "index.html"
    html = candidate.with_name(candidate.name + ".html") if relative else root / "index.html"
    if html.is_file():
        return html  # /chat -> chat.html
    if "." in Path(relative).name:
        return None  # a missing asset is a 404, not a page
    return root / "index.html"


def _cache_headers(file: Path) -> dict[str, str]:
    if "_next" in file.parts and "static" in file.parts:
        return {"Cache-Control": "public, max-age=31536000, immutable"}  # file names carry a hash
    return {"Cache-Control": "no-cache"}


async def ui_fallback(scope: Scope, receive: Receive, send: Send) -> None:
    """Starlette router default: called only when no route matched."""
    if scope["type"] != "http":
        return
    path = scope.get("path", "/")
    response: Response
    if scope.get("method") not in ("GET", "HEAD") or _is_reserved(path):
        response = JSONResponse(NOT_FOUND, status_code=404)
    else:
        file = resolve(Path(settings.frontend_dist), path)
        if file is None:
            response = JSONResponse(NOT_FOUND, status_code=404)
        else:
            response = FileResponse(file, headers=_cache_headers(file))
    await response(scope, receive, send)
