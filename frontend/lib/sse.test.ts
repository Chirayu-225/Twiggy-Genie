import { describe, expect, it } from "vitest";
import { SSEParser, toChatEvent, type RawEvent } from "./sse";

function parse(chunks: string[], flush = true): RawEvent[] {
  const events: RawEvent[] = [];
  const parser = new SSEParser((e) => events.push(e));
  chunks.forEach((c) => parser.push(c));
  if (flush) parser.flush();
  return events;
}

describe("SSEParser", () => {
  it("splits several events in one chunk", () => {
    const events = parse(['event: start\ndata: {"conversation_id": 1}\n\nevent: text_delta\ndata: {"text": "Hi"}\n\n']);
    expect(events).toEqual([
      { event: "start", data: '{"conversation_id": 1}' },
      { event: "text_delta", data: '{"text": "Hi"}' },
    ]);
  });

  it("joins multi-line data with newlines", () => {
    expect(parse(["event: x\ndata: line one\ndata: line two\n\n"])).toEqual([{ event: "x", data: "line one\nline two" }]);
  });

  it("waits for the rest of an event cut in the middle of a chunk", () => {
    const parts = ["eve", 'nt: text_delta\nda', 'ta: {"text": "Hel', 'lo"}\n', "\n", "event: done\ndata: {}\n\n"];
    expect(parse(parts)).toEqual([
      { event: "text_delta", data: '{"text": "Hello"}' },
      { event: "done", data: "{}" },
    ]);
  });

  it("handles CRLF, also when CR and LF arrive in different chunks", () => {
    expect(parse(["event: a\r\ndata: 1\r", "\n\r\n"])).toEqual([{ event: "a", data: "1" }]);
  });

  it("ignores comments, defaults the event name, and keeps an unfinished event until flush", () => {
    expect(parse([": keep-alive\n\ndata: plain\n\n"])).toEqual([{ event: "message", data: "plain" }]);
    expect(parse(["event: done\ndata: {}"], false)).toEqual([]);
    expect(parse(["event: done\ndata: {}"])).toEqual([{ event: "done", data: "{}" }]);
  });

  it("keeps a colon inside the value and only strips one leading space", () => {
    expect(parse(["data:  a: b\n\n"])).toEqual([{ event: "message", data: " a: b" }]);
  });
});

describe("toChatEvent", () => {
  it("types known events", () => {
    expect(toChatEvent({ event: "cart", data: '{"total": 343}' })).toEqual({ type: "cart", data: { total: 343 } });
  });

  it("ignores unknown events and bad JSON", () => {
    expect(toChatEvent({ event: "ping", data: "{}" })).toBeNull();
    expect(toChatEvent({ event: "message", data: "{}" })).toBeNull();
    expect(toChatEvent({ event: "text_reset", data: '{"text": ""}' })).toEqual({ type: "text_reset", data: { text: "" } });
    expect(toChatEvent({ event: "text_delta", data: "{not json" })).toBeNull();
    expect(toChatEvent({ event: "text_delta", data: "42" })).toBeNull();
  });
});
