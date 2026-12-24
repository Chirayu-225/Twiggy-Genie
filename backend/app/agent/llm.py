"""LLM access: one small client for OpenAI-compatible chat completions, and a model chain
that falls back from one model to the next.

Gemini and Groq both serve the OpenAI chat completions shape, so one class covers both.
Streaming uses server-sent events; text arrives as deltas and tool calls arrive in pieces.
"""

import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import anyio
import httpx

from app.config import settings

logger = logging.getLogger(__name__)


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON text, as the model wrote it
    extra: dict[str, Any] = field(default_factory=dict)  # other fields (e.g. Gemini thought signatures), sent back unchanged

    def to_message(self) -> dict[str, Any]:
        return {"id": self.id, "type": "function", "function": {"name": self.name, "arguments": self.arguments}, **self.extra}


@dataclass
class Completion:
    text: str
    tool_calls: list[ToolCall]
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int


@dataclass
class CallRecord:
    provider: str
    model: str
    status: str  # ok or error
    latency_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost: float = 0.0
    error_kind: str | None = None


class LLMError(Exception):
    """kind: rate_limit, server, timeout, network, not_found, client, empty, config or unavailable."""

    def __init__(self, kind: str, message: str, status: int | None = None, retry_after: float | None = None,
                 daily: bool = False):
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.retry_after = retry_after
        self.daily = daily  # a 429 for a per-day quota: waiting a minute does not help


def _retry_after(headers: httpx.Headers, body: str) -> float | None:
    value = headers.get("retry-after")
    if value:
        try:
            return float(value)
        except ValueError:
            pass
    match = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', body)  # Gemini puts it in the error body
    return float(match.group(1)) if match else None


# Groq: "requests per day (RPD)". Gemini: quotaId "GenerateRequestsPerDayPerProjectPerModel-FreeTier".
DAILY_QUOTA = re.compile(r"per\s*day|\bRPD\b|\bTPD\b", re.IGNORECASE)


def error_from_response(status: int, headers: httpx.Headers, body: str) -> LLMError:
    short = body[:300]
    if status == 429:
        return LLMError("rate_limit", f"429 rate limited: {short}", status, _retry_after(headers, body),
                        daily=bool(DAILY_QUOTA.search(body)))
    if status >= 500:
        return LLMError("server", f"{status} server error: {short}", status, _retry_after(headers, body))
    if status == 404:
        return LLMError("not_found", f"404 model not found: {short}", status)
    return LLMError("client", f"{status} request refused: {short}", status)


# Google's documented value for a function call that Gemini did not make, so it has no real signature.
DUMMY_SIGNATURE = "skip_thought_signature_validator"


def _signature(call: dict[str, Any]) -> str | None:
    return ((call.get("extra_content") or {}).get("google") or {}).get("thought_signature")


def _sign(call: dict[str, Any]) -> dict[str, Any]:
    extra = call.get("extra_content") or {}
    google = {**(extra.get("google") or {}), "thought_signature": DUMMY_SIGNATURE}
    return {**call, "extra_content": {**extra, "google": google}}


def messages_for(provider_name: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The history in the form that this provider accepts. The input is not changed.

    Gemini 3 refuses a function call without its thought signature. A real signature goes back
    unchanged. Gemini signs only the first call of a parallel group, so a group with a real signature
    is left as it is. A group with none (made by another model, or old history) gets the dummy.
    Other providers get only the standard fields, so never extra_content.
    """
    out = []
    for message in messages:
        calls = message.get("tool_calls")
        if calls:
            if provider_name != "gemini":
                calls = [{k: c[k] for k in ("id", "type", "function") if k in c} for c in calls]
            elif not any(_signature(c) for c in calls):
                calls = [_sign(c) for c in calls]
            message = {**message, "tool_calls": calls}
        out.append(message)
    return out


class OpenAICompatProvider:
    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str,
        model: str,
        connect_timeout: float = 8,
        first_byte_timeout: float = 45,
        transport: httpx.AsyncBaseTransport | None = None,  # tests pass a mock transport
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self.model = model
        # read = the longest wait for the next bytes, so also the wait for the first byte
        self.timeout = httpx.Timeout(connect=connect_timeout, read=first_byte_timeout, write=30, pool=10)
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self.timeout, transport=self._transport)

    async def stream(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> AsyncIterator[str | Completion]:
        """Yield text deltas, then one Completion. Raises LLMError."""
        if not self._api_key or not self.model:
            raise LLMError("config", f"{self.name} has no API key or model set")
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages_for(self.name, messages),
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        headers = {"Authorization": f"Bearer {self._api_key}"}
        started = time.monotonic()
        text: list[str] = []
        calls: dict[int, dict[str, Any]] = {}
        usage: dict[str, Any] = {}
        try:
            async with self._client() as client:
                async with client.stream("POST", f"{self.base_url}/chat/completions", headers=headers, json=body) as response:
                    if response.status_code != 200:
                        raw = (await response.aread()).decode(errors="replace")
                        raise error_from_response(response.status_code, response.headers, raw)
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data)
                        except ValueError as error:
                            raise LLMError("server", f"{self.name} sent a broken stream chunk") from error
                        usage = chunk.get("usage") or usage
                        for choice in chunk.get("choices") or []:
                            delta = choice.get("delta") or {}
                            if delta.get("content"):
                                text.append(delta["content"])
                                yield delta["content"]
                            for piece in delta.get("tool_calls") or []:
                                _merge_tool_call(calls, piece)
        except httpx.TimeoutException as error:
            raise LLMError("timeout", f"{self.name} timed out") from error
        except httpx.TransportError as error:
            raise LLMError("network", f"{self.name} network error: {type(error).__name__}") from error
        tool_calls = [
            ToolCall(id=c["id"] or f"call_{i}", name=c["name"], arguments=c["arguments"] or "{}", extra=c["extra"])
            for i, c in sorted(calls.items())
        ]
        yield Completion(
            text="".join(text),
            tool_calls=tool_calls,
            provider=self.name,
            model=self.model,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            latency_ms=int((time.monotonic() - started) * 1000),
        )


def _merge_tool_call(calls: dict[int, dict[str, Any]], piece: dict[str, Any]) -> None:
    """Tool calls stream in pieces keyed by index. Some providers send the whole call at once and no index."""
    index = piece.get("index")
    if index is None and calls and not piece.get("id") and not (piece.get("function") or {}).get("name"):
        index = max(calls)  # a later piece of the last call, e.g. its thought signature
    if index is None:
        same_id = [i for i, c in calls.items() if piece.get("id") and c["id"] == piece.get("id")]
        index = same_id[0] if same_id else len(calls)
    entry = calls.setdefault(index, {"id": None, "name": "", "arguments": "", "extra": {}})
    if piece.get("id"):
        entry["id"] = piece["id"]
    function = piece.get("function") or {}
    if function.get("name") and not entry["name"]:
        entry["name"] = function["name"]
    if function.get("arguments"):
        entry["arguments"] += function["arguments"]
    for key, value in piece.items():
        if key not in ("index", "id", "type", "function"):
            entry["extra"][key] = _merged(entry["extra"].get(key), value)


def _merged(old: Any, new: Any) -> Any:
    """Join nested objects, so a later piece cannot erase a signature that came before it."""
    if isinstance(old, dict) and isinstance(new, dict):
        return {**old, **{k: _merged(old.get(k), v) for k, v in new.items()}}
    return old if new is None else new


Sleep = Callable[[float], Awaitable[None]]
COOLDOWN_KINDS = {"rate_limit", "server", "timeout", "network"}
# The model refused this request (400 bad request, 413 too large, 422 not valid). Another model may accept it.
MODEL_SPECIFIC_STATUS = {400, 413, 422}


def is_empty(completion: Completion) -> bool:
    """No text and no tool call. gpt-oss models sometimes do this with HTTP 200."""
    return not completion.text.strip() and not completion.tool_calls


@dataclass
class ModelEntry:
    provider: OpenAICompatProvider  # one provider object = one model
    cooling_until: float = 0.0  # monotonic seconds
    removed: bool = False

    @property
    def label(self) -> str:
        return f"{self.provider.name}:{self.provider.model}"


class LLMRouter:
    """A chain of models, each with its own cooldown. The chain keeps its state for the process.

    - 429, 5xx, timeout or network error: the model cools down (retry-after if given, else
      default_cooldown, at most max_cooldown) and the next model is tried at once. Only the last
      available model may wait once for a retry-after of up to last_model_max_wait seconds.
    - 404: the model is out for the rest of the process (one warning in the log).
    - 400, 413 or 422: the next model is tried at once, with no cooldown (see MODEL_SPECIFIC_STATUS).
    - Another 4xx (such as a bad key): stop, no fallback.
    - An empty reply (no text, no tool call): recorded as an error, then the next model, no cooldown.
      The last available model gets the request once more, because no other model is left.
    - A model with no key or name is skipped.
    - After text has started to stream, no switch: the error goes up.
    """

    def __init__(self, providers: list, *, sleep: Sleep = anyio.sleep, clock: Callable[[], float] = time.monotonic,
                 default_cooldown: float | None = None, max_cooldown: float | None = None,
                 last_model_max_wait: float | None = None, price_in: float | None = None,
                 price_out: float | None = None) -> None:
        self.entries = [ModelEntry(p) for p in providers]
        self.sleep = sleep
        self.clock = clock
        self.default_cooldown = settings.llm_default_cooldown_seconds if default_cooldown is None else default_cooldown
        self.max_cooldown = settings.llm_max_cooldown_seconds if max_cooldown is None else max_cooldown
        self.last_model_max_wait = (settings.llm_last_model_max_wait_seconds if last_model_max_wait is None
                                    else last_model_max_wait)
        self.price_in = settings.llm_price_input_per_million if price_in is None else price_in
        self.price_out = settings.llm_price_output_per_million if price_out is None else price_out

    def _cost(self, completion: Completion) -> float:
        return ((completion.input_tokens or 0) * self.price_in + (completion.output_tokens or 0) * self.price_out) / 1e6

    def available(self) -> list[ModelEntry]:
        now = self.clock()
        return [e for e in self.entries if not e.removed and e.cooling_until <= now]

    def _cool(self, entry: ModelEntry, error: LLMError) -> None:
        seconds = min(error.retry_after if error.retry_after is not None else self.default_cooldown, self.max_cooldown)
        entry.cooling_until = self.clock() + seconds

    async def stream(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], record: Callable[[CallRecord], Awaitable[None]]
    ) -> AsyncIterator[str | Completion]:
        candidates = self.available()
        if not candidates:
            raise LLMError("unavailable", "Every model is cooling down or removed")
        last: LLMError | None = None
        for position, entry in enumerate(candidates):
            provider = entry.provider
            is_last = position == len(candidates) - 1
            waited = retried_empty = False
            while True:
                started = time.monotonic()
                sent_text = empty = False
                try:
                    async for item in provider.stream(messages, tools):
                        if isinstance(item, Completion):
                            empty = is_empty(item)
                            await record(CallRecord(
                                provider.name, provider.model, "error" if empty else "ok", item.latency_ms,
                                item.input_tokens, item.output_tokens, self._cost(item), "empty" if empty else None,
                            ))
                            if empty:
                                last = LLMError("empty", f"{entry.label} returned no text and no tool call")
                                break
                            yield item
                            return
                        sent_text = sent_text or bool(item.strip())
                        yield item
                except LLMError as error:
                    last = error
                    if error.kind != "config":
                        latency = int((time.monotonic() - started) * 1000)
                        await record(CallRecord(provider.name, provider.model, "error", latency, error_kind=error.kind))
                    if sent_text or (error.kind == "client" and error.status not in MODEL_SPECIFIC_STATUS):
                        raise  # part of the answer is already on screen, or no other model can help
                    if error.kind == "not_found":
                        entry.removed = True
                        logger.warning("LLM model %s returned 404; removed until restart", entry.label)
                    elif error.kind in COOLDOWN_KINDS:
                        if is_last and not waited and error.retry_after is not None:
                            waited = True  # the only wait: last model, once, at most a few seconds
                            await self.sleep(min(error.retry_after, self.last_model_max_wait))
                            continue
                        self._cool(entry, error)
                if empty and is_last and not retried_empty:
                    retried_empty = True
                    continue
                break  # next model, at once
        raise last or LLMError("unavailable", "No LLM model is configured")


def build_router() -> LLMRouter:
    providers = []
    for name, base_url, key, models in (
        ("gemini", settings.gemini_base_url, settings.gemini_api_key, settings.gemini_models),
        ("groq", settings.groq_base_url, settings.groq_api_key, settings.groq_models),
    ):
        for model in settings.model_list(models):
            providers.append(OpenAICompatProvider(
                name, base_url, key.get_secret_value(), model,
                settings.llm_connect_timeout_seconds, settings.llm_first_byte_timeout_seconds,
            ))
    return LLMRouter(providers)


_router: LLMRouter | None = None


def get_llm_router() -> LLMRouter:
    """FastAPI dependency. One chain per process, so cooldowns and removals carry across requests.
    Tests override it with scripted models."""
    global _router
    if _router is None:
        _router = build_router()
    return _router
