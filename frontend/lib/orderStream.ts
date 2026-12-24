import { ApiError, readError, tokenStore } from "./api";
import { SSEParser } from "./sse";
import type { Order } from "./types";

/** The server sends at least a comment every 10 seconds. After this silence the stream counts as dead. */
export const SILENCE_MS = 30_000;

/**
 * GET /api/orders/{id}/events: the order now, and again after each status change. Ends when the server
 * closes the stream. Throws when it cannot open, breaks, goes silent or is aborted.
 */
export async function streamOrder(orderId: number, signal: AbortSignal, onOrder: (order: Order) => void): Promise<void> {
  const token = tokenStore.get();
  const silence = new AbortController();
  let timer = setTimeout(() => silence.abort(), SILENCE_MS);
  try {
    const response = await fetch(`/api/orders/${orderId}/events`, {
      headers: { Accept: "text/event-stream", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      signal: AbortSignal.any([signal, silence.signal]),
    });
    if (!response.ok || !response.body) {
      const body: unknown = await response.json().catch(() => null);
      throw response.ok ? new ApiError(500, "NO_STREAM", "No response stream") : readError(response.status, body);
    }
    const parser = new SSEParser((raw) => {
      if (raw.event !== "order" || signal.aborted) return;
      const order = JSON.parse(raw.data) as Order;
      if (order.id === orderId) onOrder(order);
    });
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      clearTimeout(timer);
      timer = setTimeout(() => silence.abort(), SILENCE_MS);
      parser.push(value);
    }
    parser.flush();
  } finally {
    clearTimeout(timer);
  }
}

export const CHECK_MS = 3000;

/**
 * Keeps an order up to date: the stream first, and if it fails or ends before the order does, a check
 * every 3 seconds. Returns the function that stops both.
 */
export function followOrder(orderId: number, onOrder: (order: Order) => void, check: () => Promise<Order>): () => void {
  const controller = new AbortController();
  let timer: ReturnType<typeof setInterval> | undefined;
  let last: Order | undefined;
  const seen = (order: Order) => {
    if (controller.signal.aborted) return;
    last = order;
    onOrder(order);
  };
  streamOrder(orderId, controller.signal, seen)
    .catch(() => undefined)
    .then(() => {
      if (controller.signal.aborted || last?.status === "DELIVERED" || last?.status === "CANCELLED") return;
      timer = setInterval(() => {
        check().then(seen, () => undefined); // a failed check is tried again on the next tick
      }, CHECK_MS);
    });
  return () => {
    controller.abort();
    clearInterval(timer);
  };
}
