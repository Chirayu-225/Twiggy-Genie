"""GET /health: is the app up and can it reach the database?

Render restarts an instance whose check fails, and stops waiting for an answer after 5 seconds. So:
- one own connection, kept open: a check costs one small query, and busy chats cannot block it;
- a limit of 4 seconds, so a database that hangs gives a 503 and not a timeout.
"""

import logging

import anyio
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text

from app.config import settings

logger = logging.getLogger(__name__)
router = APIRouter()
LIMIT_SECONDS = 4.0
engine = create_engine(settings.sqlalchemy_url, pool_size=1, max_overflow=0, pool_timeout=3, pool_pre_ping=True,
                       hide_parameters=True, connect_args={"connect_timeout": 3})


def ask_database() -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


@router.api_route("/health", methods=["GET", "HEAD"])  # some uptime monitors send HEAD
async def health() -> JSONResponse:
    try:
        with anyio.fail_after(LIMIT_SECONDS):
            await anyio.to_thread.run_sync(ask_database, abandon_on_cancel=True)
    except Exception as error:  # any reason counts. The text stays out of the reply: it can name the host.
        logger.warning("Health check failed: %s", type(error).__name__)
        return JSONResponse({"status": "database unavailable"}, status_code=503)
    return JSONResponse({"status": "ok"})
