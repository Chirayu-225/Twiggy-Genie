from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.routing import Route

from app import health
from app.errors import CommerceError
from app.mcp_server import MCPEndpoint, build_mcp_app, mcp
from app.routes import auth, cart, chat, eval, groups, orders, profile, restaurants, suggestions
from app.static_ui import ui_fallback


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.mcp_app = build_mcp_app()
    async with mcp.session_manager.run():
        yield
    app.state.mcp_app = None


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
for module in (auth, profile, eval, restaurants, cart, orders, chat, suggestions, groups):
    app.include_router(module.router, prefix="/api")
app.include_router(health.router)
# MCP on the same origin. A Route (not a Mount) keeps the exact path /mcp, with no redirect to /mcp/.
app.router.routes.append(Route("/mcp", endpoint=MCPEndpoint()))
# The UI is served only when no route matched, so it can never shadow the API.
app.router.default = ui_fallback


@app.exception_handler(RequestValidationError)
def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    # The default 422 body repeats the input, which can hold a password.
    detail = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in error.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


@app.exception_handler(CommerceError)
def commerce_error(request: Request, error: CommerceError) -> JSONResponse:
    return JSONResponse({"detail": error.to_dict()}, status_code=error.status_code)
