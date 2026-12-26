"""Orders. Logic lives in app.services.orders."""

import logging
import time
from collections.abc import AsyncIterator

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import bearer, get_current_user
from app.clock import Clock, get_clock
from app.db import SessionLocal, get_session
from app.errors import CommerceError
from app.models import User
from app.services import orders as service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/orders", tags=["orders"])

FINAL = ("DELIVERED", "CANCELLED")
CHECK_SECONDS = 2.0  # between two looks at the order
KEEP_ALIVE_SECONDS = 10.0  # a comment line when nothing changed, so proxies and the browser know the stream lives
MAX_STREAM_SECONDS = 15 * 60.0


class PlaceBody(BaseModel):
    confirmation_id: str = Field(min_length=1, max_length=100)
    extra_confirm: bool = Field(default=False, strict=True)  # only a real JSON true counts


@router.post("/preview")
def preview_order(
    max_eta: int | None = Query(None, ge=1),  # minutes; a slower order gets a warning
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.PreviewOut:
    return service.preview_order(session, user, clock(), max_eta)


@router.post("", status_code=201)
def place_order(
    body: PlaceBody,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.OrderOut:
    return service.place_order(session, user, body.confirmation_id, body.extra_confirm, clock())


@router.get("")
def list_orders(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> list[service.OrderOut]:
    return service.list_orders(session, user, clock())


@router.get("/{order_id}")
def get_order(
    order_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.OrderOut:
    return service.get_order(session, user, order_id, clock())


@router.post("/{order_id}/cancel")
def cancel_order(
    order_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    clock: Clock = Depends(get_clock),
) -> service.OrderOut:
    return service.cancel_order(session, user, order_id, clock())


@router.get("/{order_id}/events")
async def order_events(
    order_id: int,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    clock: Clock = Depends(get_clock),
) -> StreamingResponse:
    """Server-sent events: the order at once, then after each status change, until it is delivered or cancelled.

    Each look opens its own session and closes it before the wait. So there is no Depends(get_session) or
    Depends(get_current_user) here: FastAPI would keep their connection until the stream ends, and the pool has 7.
    """

    def look() -> service.OrderOut:
        with SessionLocal() as session:
            return service.get_order(session, get_current_user(credentials, session), order_id, clock())

    first = await anyio.to_thread.run_sync(look)  # 401 and 404 are normal JSON errors, before the stream starts

    async def events() -> AsyncIterator[str]:
        order, ends = first, time.monotonic() + MAX_STREAM_SECONDS
        yield f"event: order\ndata: {order.model_dump_json()}\n\n"
        sent = time.monotonic()
        while order.status not in FINAL and time.monotonic() < ends:
            await anyio.sleep(CHECK_SECONDS)
            try:
                latest = await anyio.to_thread.run_sync(look)
            except (CommerceError, HTTPException):  # the order is gone, or a new login replaced the token
                return
            except Exception:
                logger.exception("order stream failed")  # the UI then asks every few seconds itself
                return
            if latest.status != order.status:
                yield f"event: order\ndata: {latest.model_dump_json()}\n\n"
                sent = time.monotonic()
            elif time.monotonic() - sent >= KEEP_ALIVE_SECONDS:
                yield ": keep-alive\n\n"
                sent = time.monotonic()
            order = latest

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
