import type { Cart, CartLine, ChatEvent, HistoryMessage, Order, Preview } from "./types";

export type ToolTrace = {
  id: string;
  name: string;
  arguments: unknown;
  status: "running" | "ok" | "error";
  summary?: string;
  code?: string | null;
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  text: string;
  tools: ToolTrace[];
  streaming: boolean;
  error?: string;
};

export type ChatState = {
  conversationId: number | null;
  messages: ChatMessage[];
  cart: Cart | null;
  preview: Preview | null;
  previewStale: boolean; // the cart changed after the preview, so its confirmation id is void
  order: Order | null;
  streaming: boolean;
  model: string | null;
};

export type ChatAction =
  | { type: "send"; text: string }
  | { type: "event"; event: ChatEvent }
  | { type: "failed"; code: string; message: string }
  | { type: "stopped" }
  | { type: "ended" }
  | { type: "cart_loaded"; cart: Cart }
  | { type: "order_updated"; order: Order }
  | { type: "dismiss_preview" }
  | { type: "history"; conversationId: number; messages: ChatMessage[] }
  | { type: "reset" };

export const initialChatState: ChatState = {
  conversationId: null,
  messages: [],
  cart: null,
  preview: null,
  previewStale: false,
  order: null,
  streaming: false,
  model: null,
};

const TOOL_LABELS: Record<string, string> = {
  search_restaurants: "Searching restaurants",
  get_menu: "Reading the menu",
  add_to_cart: "Adding to cart",
  view_cart: "Checking the cart",
  preview_order: "Preparing the order preview",
  place_order: "Placing the order",
  track_order: "Tracking the order",
  cancel_order: "Cancelling the order",
  update_cart_item: "Changing a quantity",
  remove_from_cart: "Removing from cart",
  clear_cart: "Clearing the cart",
};

export function toolLabel(name: string): string {
  return TOOL_LABELS[name] ?? name.replaceAll("_", " ");
}

const ERROR_TEXT: Record<string, string> = {
  LLM_UNAVAILABLE: "The AI models are busy. Try again in a minute.",
  CONVERSATION_BUSY: "This chat is still answering your last message. Wait for it to finish.",
  AGENT_ERROR: "Something went wrong. Please try again.",
  NETWORK: "Could not reach the server. Check your connection and try again.",
};

export function friendlyError(code: string, message: string): string {
  return ERROR_TEXT[code] ?? message;
}

/** True when the cart holds exactly the preview's dishes and quantities. */
export function sameItems(a: CartLine[], b: CartLine[]): boolean {
  const key = (lines: CartLine[]) =>
    lines
      .map((l) => `${l.dish_id}:${l.qty}`)
      .sort()
      .join(",");
  return key(a) === key(b);
}

let nextId = 0;
const newId = (prefix: string) => `${prefix}-${Date.now()}-${nextId++}`;

function updateLastAssistant(state: ChatState, change: (m: ChatMessage) => ChatMessage): ChatState {
  const messages = [...state.messages];
  let index = messages.length - 1;
  if (index < 0 || messages[index].role !== "assistant") {
    messages.push({ id: newId("a"), role: "assistant", text: "", tools: [], streaming: state.streaming });
    index = messages.length - 1;
  }
  messages[index] = change(messages[index]);
  return { ...state, messages };
}

function withCart(state: ChatState, cart: Cart): ChatState {
  const stale = state.preview !== null && (state.previewStale || !sameItems(state.preview.items, cart.items));
  return { ...state, cart, previewStale: stale };
}

function applyEvent(state: ChatState, event: ChatEvent): ChatState {
  switch (event.type) {
    case "start":
      return { ...state, conversationId: event.data.conversation_id };
    case "text_delta":
      return updateLastAssistant(state, (m) => ({ ...m, text: m.text + event.data.text }));
    case "text_reset": // the server took back its last answer: `text` is what stays
      return updateLastAssistant(state, (m) => ({ ...m, text: event.data.text }));
    case "tool_call": {
      const trace: ToolTrace = { id: event.data.id, name: event.data.name, arguments: event.data.arguments, status: "running" };
      return updateLastAssistant(state, (m) => ({ ...m, tools: [...m.tools, trace] }));
    }
    case "tool_result": {
      const { id, name, summary, is_error, code, data } = event.data;
      let next = updateLastAssistant(state, (m) => ({
        ...m,
        tools: m.tools.map((t) => (t.id === id ? { ...t, status: is_error ? "error" : "ok", summary, code } : t)),
      }));
      if (!is_error && data) {
        if (name === "preview_order") next = { ...next, preview: data as Preview, previewStale: false };
        if (name === "place_order") next = { ...next, order: data as Order, preview: null, previewStale: false };
        if ((name === "track_order" || name === "cancel_order") && (data as Order).id === next.order?.id) {
          next = { ...next, order: data as Order };
        }
      }
      return next;
    }
    case "cart":
      return withCart(state, event.data);
    case "done": {
      const next = updateLastAssistant(state, (m) => ({ ...m, streaming: false }));
      return { ...next, streaming: false, model: event.data.usage?.model ?? state.model };
    }
    case "error":
      return updateLastAssistant(state, (m) => ({ ...m, error: friendlyError(event.data.code, event.data.message) }));
    default:
      return state;
  }
}

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case "send":
      return {
        ...state,
        streaming: true,
        messages: [
          ...state.messages,
          { id: newId("u"), role: "user", text: action.text, tools: [], streaming: false },
          { id: newId("a"), role: "assistant", text: "", tools: [], streaming: true },
        ],
      };
    case "event":
      return applyEvent(state, action.event);
    case "failed": {
      const next = updateLastAssistant(state, (m) => ({
        ...m,
        streaming: false,
        error: friendlyError(action.code, action.message),
        tools: m.tools.map((t) => (t.status === "running" ? { ...t, status: "error", code: action.code } : t)),
      }));
      return { ...next, streaming: false };
    }
    case "stopped": {
      const next = updateLastAssistant(state, (m) => ({
        ...m,
        streaming: false,
        text: m.text ? `${m.text} (stopped)` : "(stopped)",
        tools: m.tools.map((t) => (t.status === "running" ? { ...t, status: "error", code: "STOPPED" } : t)),
      }));
      return { ...next, streaming: false };
    }
    case "ended": {
      // The stream closed. Normally "done" came first; if not, stop the spinner anyway.
      if (!state.streaming) return state;
      const next = updateLastAssistant(state, (m) => ({ ...m, streaming: false }));
      return { ...next, streaming: false };
    }
    case "cart_loaded":
      return withCart(state, action.cart);
    case "order_updated":
      return { ...state, order: action.order };
    case "dismiss_preview":
      return { ...state, preview: null, previewStale: false };
    case "history":
      return { ...initialChatState, cart: state.cart, order: state.order, conversationId: action.conversationId, messages: action.messages };
    case "reset":
      return { ...initialChatState, cart: state.cart, order: state.order };
    default:
      return state;
  }
}

/** Saved conversation rows (user, assistant with tool calls, tool results) as chat messages. */
export function historyToMessages(rows: HistoryMessage[]): ChatMessage[] {
  const messages: ChatMessage[] = [];
  for (const [index, row] of rows.entries()) {
    const last = messages[messages.length - 1];
    if (row.role === "user") {
      messages.push({ id: `h${index}`, role: "user", text: row.content, tools: [], streaming: false });
    } else if (row.role === "assistant") {
      const tools: ToolTrace[] = (row.tool_calls ?? []).map((call) => {
        let args: unknown = call.function.arguments;
        try {
          args = JSON.parse(call.function.arguments);
        } catch {
          /* keep the raw text */
        }
        return { id: call.id, name: call.function.name, arguments: args, status: "running" };
      });
      if (last?.role === "assistant") {
        messages[messages.length - 1] = { ...last, text: last.text + row.content, tools: [...last.tools, ...tools] };
      } else {
        messages.push({ id: `h${index}`, role: "assistant", text: row.content, tools, streaming: false });
      }
    } else if (row.role === "tool" && last?.role === "assistant") {
      messages[messages.length - 1] = {
        ...last,
        tools: last.tools.map((t) =>
          t.id === row.tool_call_id
            ? { ...t, status: row.is_error ? "error" : "ok", summary: row.summary, code: row.code ?? null }
            : t,
        ),
      };
    }
  }
  return messages;
}
