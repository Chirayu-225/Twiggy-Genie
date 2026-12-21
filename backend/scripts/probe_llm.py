"""Check the real LLM setup with the keys in .env. Prints no keys.

For each provider: lists the models the key can use, then sends one tiny tool-calling request
(plain and streaming) with the real Twiggy tool schemas, and prints the model, status,
rate-limit headers, and whether tool calls and streaming work.

Run from the backend folder:
    python scripts/probe_llm.py                       # models from GEMINI_MODELS / GROQ_MODELS, or a few candidates
    python scripts/probe_llm.py --gemini MODEL --groq MODEL
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.agent.tools import to_openai_tool  # noqa: E402
from app.config import settings  # noqa: E402
from app.mcp_server import mcp  # noqa: E402

# Model ids with these words are not chat models (embeddings, speech, images, safety filters).
NOT_CHAT = ("embed", "tts", "whisper", "image", "imagen", "veo", "audio", "guard", "aqa", "vision", "live", "native")
MAX_CANDIDATES = 4
QUESTION = "Find veg restaurants in Bengaluru."


def interesting(headers: httpx.Headers) -> dict[str, str]:
    return {k: v for k, v in headers.items() if any(w in k.lower() for w in ("ratelimit", "retry", "quota", "limit"))}


async def list_models(client: httpx.AsyncClient, base: str, key: str) -> list[str]:
    response = await client.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"})
    print(f"  GET /models -> {response.status_code}")
    if response.status_code != 200:
        print("  ", response.text[:300])
        return []
    ids = sorted(m["id"].removeprefix("models/") for m in response.json().get("data", []))
    print(f"  {len(ids)} models: {', '.join(ids)}")
    return ids


async def probe(client: httpx.AsyncClient, base: str, key: str, model: str, tools: list) -> bool:
    print(f"\n  --- {model} ---")
    body = {"model": model, "messages": [{"role": "user", "content": QUESTION}], "tools": tools, "tool_choice": "auto"}
    headers = {"Authorization": f"Bearer {key}"}
    started = time.monotonic()
    response = await client.post(f"{base}/chat/completions", headers=headers, json=body)
    ms = int((time.monotonic() - started) * 1000)
    print(f"  plain: HTTP {response.status_code} in {ms} ms")
    print(f"  rate-limit headers: {json.dumps(interesting(response.headers))}")
    if response.status_code != 200:
        print("  error body:", response.text[:400])
        return False
    data = response.json()
    message = data["choices"][0]["message"]
    calls = message.get("tool_calls") or []
    print(f"  tool call: {[c['function']['name'] + ' ' + c['function']['arguments'] for c in calls] or 'NONE'}")
    print(f"  usage: {data.get('usage')}")

    body |= {"stream": True, "stream_options": {"include_usage": True}}
    chunks, streamed_calls, usage = 0, [], None
    async with client.stream("POST", f"{base}/chat/completions", headers=headers, json=body) as stream:
        print(f"  stream: HTTP {stream.status_code}, content-type {stream.headers.get('content-type')}")
        if stream.status_code != 200:
            print("  error body:", (await stream.aread()).decode()[:400])
            return False
        async for line in stream.aiter_lines():
            if line.startswith("data:") and line[5:].strip() != "[DONE]":
                chunks += 1
                chunk = json.loads(line[5:])
                usage = chunk.get("usage") or usage
                for choice in chunk.get("choices") or []:
                    for piece in (choice.get("delta") or {}).get("tool_calls") or []:
                        name = (piece.get("function") or {}).get("name")
                        if name:
                            streamed_calls.append(name)
    print(f"  stream: {chunks} chunks, tool calls {streamed_calls or 'NONE'}, usage {usage}")
    works = bool(calls) and bool(streamed_calls)
    print(f"  RESULT: tool calls {'OK' if calls else 'NO'}, streaming tool calls {'OK' if streamed_calls else 'NO'}")
    return works


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gemini")
    parser.add_argument("--groq")
    args = parser.parse_args()
    tools = [to_openai_tool(t) for t in await mcp.list_tools()]
    providers = [
        ("gemini", settings.gemini_base_url, settings.gemini_api_key.get_secret_value(),
         [args.gemini] if args.gemini else settings.model_list(settings.gemini_models)),
        ("groq", settings.groq_base_url, settings.groq_api_key.get_secret_value(),
         [args.groq] if args.groq else settings.model_list(settings.groq_models)),
    ]
    async with httpx.AsyncClient(timeout=60) as client:
        for name, base, key, chosen in providers:
            print(f"\n===== {name} ({base}) =====")
            if not key:
                print("  no API key in .env; skipped")
                continue
            ids = await list_models(client, base, key)
            candidates = chosen if chosen else [m for m in ids if not any(w in m.lower() for w in NOT_CHAT)][-MAX_CANDIDATES:]
            working = []
            for model in candidates:
                if await probe(client, base, key, model, tools):
                    working.append(model)
            print(f"\n  {name}: working with tools + streaming: {working or 'none'}")


if __name__ == "__main__":
    asyncio.run(main())
