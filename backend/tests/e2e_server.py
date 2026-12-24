"""Test-only server for the browser smoke test: the real app (API, MCP, built UI) with a
scripted fake LLM, so no real LLM key or call is needed. Not used in production.

    python tests/e2e_server.py --port 8765 --dist ../frontend/out

Needs DATABASE_URL for a migrated and seeded test database.
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn  # noqa: E402

from app.agent.llm import Completion, LLMRouter, ToolCall, get_llm_router  # noqa: E402
from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402

REPLY = ["Added one ", "Mysore Masala Dosa ", "to your cart."]
DONE = ["That ", "step ", "is done."]


class ScriptedDemoLLM:
    """After "preview": preview_order. After a yes: place_order with the id of the last preview. After any other
    user message: add D0001 to the cart. After a tool result: a short answer in 3 pieces."""

    name, model = "fake", "scripted-demo"

    @staticmethod
    def _call(messages) -> tuple[str, dict]:
        said = messages[-1]["content"].lower()
        if said.startswith("preview"):
            return "preview_order", {}
        if said.startswith("yes"):
            ids = re.findall(r'"confirmation_id": "([^"]+)"', "".join(m["content"] or "" for m in messages))
            return "place_order", {"confirmation_id": ids[-1]}
        return "add_to_cart", {"dish_id": "D0001", "qty": 1}

    async def stream(self, messages, tools):
        if messages[-1]["role"] == "user":
            name, args = self._call(messages)
            call = ToolCall(f"call-{len(messages)}", name, json.dumps(args))
            yield Completion("", [call], self.name, self.model, 10, 5, 1)
            return
        reply = REPLY if '<tool_result tool="add_to_cart">' in messages[-1]["content"] else DONE
        for piece in reply:
            yield piece
        yield Completion("".join(reply), [], self.name, self.model, 10, 5, 1)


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
