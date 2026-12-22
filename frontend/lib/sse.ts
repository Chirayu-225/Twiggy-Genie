import type { ChatEvent } from "./types";

export type RawEvent = { event: string; data: string };

/**
 * A small parser for server-sent events, for streams read with fetch (EventSource cannot POST).
 * Push text chunks in any size; each complete event (ended by a blank line) is passed to onEvent.
 */
export class SSEParser {
  private buffer = "";

  constructor(private readonly onEvent: (event: RawEvent) => void) {}

  push(chunk: string): void {
    let text = this.buffer + chunk;
    let heldCarriageReturn = "";
    if (text.endsWith("\r")) {
      // "\r\n" may be split over two chunks: keep the "\r" until the next chunk.
      heldCarriageReturn = "\r";
      text = text.slice(0, -1);
    }
    text = text.replace(/\r\n?/g, "\n");
    let end: number;
    while ((end = text.indexOf("\n\n")) !== -1) {
      this.dispatch(text.slice(0, end));
      text = text.slice(end + 2);
    }
    this.buffer = text + heldCarriageReturn;
  }

  /** Call when the stream ends: a last event without the closing blank line is still sent. */
  flush(): void {
    const rest = this.buffer.replace(/\r\n?/g, "\n");
    this.buffer = "";
    if (rest.trim()) this.dispatch(rest);
  }

  private dispatch(block: string): void {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line === "" || line.startsWith(":")) continue; // comments and keep-alives
      const colon = line.indexOf(":");
      const field = colon === -1 ? line : line.slice(0, colon);
      let value = colon === -1 ? "" : line.slice(colon + 1);
      if (value.startsWith(" ")) value = value.slice(1);
      if (field === "event") event = value;
      else if (field === "data") data.push(value);
    }
    if (data.length > 0) this.onEvent({ event, data: data.join("\n") });
  }
}

const KNOWN_EVENTS = new Set(["start", "text_delta", "text_reset", "tool_call", "tool_result", "cart", "done", "error"]);

/** A raw event as a typed chat event. Unknown event names and bad JSON give null (ignored). */
export function toChatEvent(raw: RawEvent): ChatEvent | null {
  if (!KNOWN_EVENTS.has(raw.event)) return null;
  try {
    const data: unknown = JSON.parse(raw.data);
    if (typeof data !== "object" || data === null) return null;
    return { type: raw.event, data } as ChatEvent;
  } catch {
    return null;
  }
}
