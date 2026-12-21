"""Test-only server for the browser smoke test: the real app (API, MCP, built UI) with a
scripted fake LLM, so no real LLM key or call is needed. Not used in production.

    python tests/e2e_server.py --port 8765 --dist ../frontend/out

Needs DATABASE_URL for a migrated and seeded test database.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn  # noqa: E402

from app.agent.llm import Completion, LLMRouter, ToolCall, get_llm_router  # noqa: E402
from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402

REPLY = ["Added one ", "Mysore Masala Dosa ", "to your cart."]


class ScriptedDemoLLM:
    """After a user message: add D0001 to the cart. After the tool result: answer in 3 pieces."""

    name, model = "fake", "scripted-demo"

    async def stream(self, messages, tools):
        if messages[-1]["role"] == "user":
            call = ToolCall(f"call-{len(messages)}", "add_to_cart", json.dumps({"dish_id": "D0001", "qty": 1}))
            yield Completion("", [call], self.name, self.model, 10, 5, 1)
            return
        for piece in REPLY:
            yield piece
        yield Completion("".join(REPLY), [], self.name, self.model, 10, 5, 1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--dist", type=Path, default=Path(__file__).resolve().parents[2] / "frontend" / "out")
    args = parser.parse_args()
    settings.frontend_dist = args.dist.resolve()
    settings.mcp_internal_url = f"http://127.0.0.1:{args.port}/mcp"
    router = LLMRouter([ScriptedDemoLLM()])
    app.dependency_overrides[get_llm_router] = lambda: router
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
