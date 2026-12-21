import { ApiError, readError, tokenStore } from "./api";
import { SSEParser, toChatEvent } from "./sse";
import type { ChatEvent } from "./types";

type StreamOptions = {
  message: string;
  conversationId: number | null;
  signal: AbortSignal;
  onEvent: (event: ChatEvent) => void;
};

/** POST /api/chat and read its server-sent events from the response body. */
export async function streamChat({ message, conversationId, signal, onEvent }: StreamOptions): Promise<void> {
  const token = tokenStore.get();
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(conversationId ? { message, conversation_id: conversationId } : { message }),
    signal,
  });
  if (!response.ok || !response.body) {
    const body: unknown = await response.json().catch(() => null);
    throw response.ok ? new ApiError(500, "NO_STREAM", "No response stream") : readError(response.status, body);
  }
  const parser = new SSEParser((raw) => {
    const event = toChatEvent(raw);
    if (event) onEvent(event);
  });
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    parser.push(value);
  }
  parser.flush();
}
