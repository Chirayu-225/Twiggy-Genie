import { describe, expect, it } from "vitest";
import { chatReducer, historyToMessages, initialChatState, sameItems, type ChatState } from "./chatState";
import type { Cart, ChatEvent, HistoryMessage, Order, Preview } from "./types";

const dosa = { dish_id: "D0001", name: "Mysore Masala Dosa", price: 343, qty: 1, line_total: 343 };
const cart = (qty = 1): Cart => ({
  restaurant_id: "R001",
  restaurant_name: "Chaat Hub 1",
  items: [{ ...dosa, qty, line_total: 343 * qty }],
  total: 343 * qty,
  item_count: qty,
});
const preview: Preview = {
  confirmation_id: "cid",
  expires_at: "2026-12-22T12:10:00Z",
  restaurant_id: "R001",
  restaurant_name: "Chaat Hub 1",
  items: [dosa],
  total: 343,
  eta_minutes: 25,
  budget: 500,
  budget_warning: null,
  requires_extra_confirmation: false,
  warnings: [],
};
const order: Order = {
  id: 7,
  restaurant_id: "R001",
  restaurant_name: "Chaat Hub 1",
  status: "PLACED",
  total: 343,
  placed_at: "2026-12-22T12:00:00Z",
  eta_minutes: 25,
  items: [dosa],
  can_cancel: true,
};

function run(events: ChatEvent[], start: ChatState = chatReducer(initialChatState, { type: "send", text: "hi" })) {
  return events.reduce((s, event) => chatReducer(s, { type: "event", event }), start);
}

describe("chatReducer", () => {
  it("turns a stream into messages with tool traces and a cart", () => {
    const state = run([
      { type: "start", data: { conversation_id: 5 } },
      { type: "tool_call", data: { id: "c1", name: "add_to_cart", arguments: { dish_id: "D0001" } } },
      { type: "tool_result", data: { id: "c1", name: "add_to_cart", summary: "Cart: 1 items, ₹343", is_error: false, code: null } },
      { type: "cart", data: cart() },
      { type: "text_delta", data: { text: "Added " } },
      { type: "text_delta", data: { text: "a dosa." } },
      { type: "done", data: { conversation_id: 5, usage: { llm_calls: 2, input_tokens: 1, output_tokens: 1, provider: "gemini", model: "gemini-2.5-flash" } } },
    ]);
    expect(state.conversationId).toBe(5);
    expect(state.streaming).toBe(false);
    expect(state.model).toBe("gemini-2.5-flash");
    expect(state.messages.map((m) => m.role)).toEqual(["user", "assistant"]);
    const answer = state.messages[1];
    expect(answer.text).toBe("Added a dosa.");
    expect(answer.streaming).toBe(false);
    expect(answer.tools).toEqual([
      { id: "c1", name: "add_to_cart", arguments: { dish_id: "D0001" }, status: "ok", summary: "Cart: 1 items, ₹343", code: null },
    ]);
    expect(state.cart?.total).toBe(343);
  });

  it("keeps a running tool open until its result, and marks refusals as errors", () => {
    const running = run([{ type: "tool_call", data: { id: "c1", name: "add_to_cart", arguments: {} } }]);
    expect(running.messages[1].tools[0].status).toBe("running");
    const refused = run(
      [{ type: "tool_result", data: { id: "c1", name: "add_to_cart", summary: "ALLERGEN_CONFLICT: soy", is_error: true, code: "ALLERGEN_CONFLICT" } }],
      running,
    );
    expect(refused.messages[1].tools[0]).toMatchObject({ status: "error", code: "ALLERGEN_CONFLICT" });
  });

  it("shows a preview, makes it stale when the cart changes, and swaps it for the order", () => {
    let state = run([
      { type: "tool_result", data: { id: "p", name: "preview_order", summary: "", is_error: false, code: null, data: preview } },
    ]);
    expect(state.preview?.confirmation_id).toBe("cid");
    state = chatReducer(state, { type: "cart_loaded", cart: cart(1) });
    expect(state.previewStale).toBe(false); // same items: still valid
    state = chatReducer(state, { type: "cart_loaded", cart: cart(2) });
    expect(state.previewStale).toBe(true);
    state = chatReducer(state, { type: "cart_loaded", cart: cart(1) });
    expect(state.previewStale).toBe(true); // the server voided the id; changing back does not revive it
    state = run([{ type: "tool_result", data: { id: "o", name: "place_order", summary: "", is_error: false, code: null, data: order } }], state);
    expect(state.preview).toBeNull();
    expect(state.order?.id).toBe(7);
  });

  it("turns error events and failures into readable messages", () => {
    const busy = run([{ type: "error", data: { code: "LLM_UNAVAILABLE", message: "x" } }]);
    expect(busy.messages[1].error).toBe("The AI models are busy. Try again in a minute.");
    const conflict = chatReducer(chatReducer(initialChatState, { type: "send", text: "hi" }), {
      type: "failed",
      code: "CONVERSATION_BUSY",
      message: "x",
    });
    expect(conflict.streaming).toBe(false);
    expect(conflict.messages[1].error).toMatch(/still answering/);
  });

  it("marks a stopped answer and its running tools", () => {
    const state = chatReducer(
      run([
        { type: "text_delta", data: { text: "Look" } },
        { type: "tool_call", data: { id: "c1", name: "search_restaurants", arguments: {} } },
      ]),
      { type: "stopped" },
    );
    expect(state.streaming).toBe(false);
    expect(state.messages[1].text).toBe("Look (stopped)");
    expect(state.messages[1].tools[0].status).toBe("error");
  });

  it("ends streaming when the stream closes without a done event", () => {
    const state = chatReducer(run([{ type: "text_delta", data: { text: "Hi" } }]), { type: "ended" });
    expect(state.streaming).toBe(false);
    expect(state.messages[1].streaming).toBe(false);
  });

  it("takes back an answer on text_reset and then shows the new one", () => {
    const state = run([
      { type: "text_delta", data: { text: "Try chicken fried rice (₹250)." } },
      { type: "text_reset", data: { text: "" } },
      { type: "text_delta", data: { text: "Which dish would you like?" } },
    ]);
    expect(state.messages[1].text).toBe("Which dish would you like?");
  });

  it("ignores unknown event types", () => {
    const start = chatReducer(initialChatState, { type: "send", text: "hi" });
    const after = chatReducer(start, { type: "event", event: { type: "ping", data: {} } as unknown as ChatEvent });
    expect(after).toBe(start);
  });
});

describe("historyToMessages", () => {
  it("rebuilds messages and tool traces from saved rows", () => {
    const rows: HistoryMessage[] = [
      { role: "user", turn: 1, content: "add a dosa", tool_calls: null, tool_name: null, tool_call_id: null },
      { role: "assistant", turn: 1, content: "", tool_calls: [{ id: "c1", function: { name: "add_to_cart", arguments: '{"dish_id": "D0001"}' } }], tool_name: null, tool_call_id: null },
      { role: "tool", turn: 1, content: "{}", tool_calls: null, tool_name: "add_to_cart", tool_call_id: "c1", summary: "Cart: 1 items, ₹343", is_error: false, code: null },
      { role: "assistant", turn: 1, content: "Done.", tool_calls: null, tool_name: null, tool_call_id: null },
    ];
    const messages = historyToMessages(rows);
    expect(messages.map((m) => [m.role, m.text])).toEqual([
      ["user", "add a dosa"],
      ["assistant", "Done."],
    ]);
    expect(messages[1].tools).toEqual([
      { id: "c1", name: "add_to_cart", arguments: { dish_id: "D0001" }, status: "ok", summary: "Cart: 1 items, ₹343", code: null },
    ]);
  });
});

describe("sameItems", () => {
  it("ignores order but not quantities", () => {
    const other = { ...dosa, dish_id: "D0005" };
    expect(sameItems([dosa, other], [other, dosa])).toBe(true);
    expect(sameItems([dosa], [{ ...dosa, qty: 2 }])).toBe(false);
  });
});
