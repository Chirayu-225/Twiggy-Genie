import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CHECK_MS, followOrder, SILENCE_MS } from "./orderStream";
import type { Order, OrderStatus } from "./types";

const order = (status: OrderStatus, id = 7) => ({ id, status }) as Order;
const event = (value: Order) => `event: order\ndata: ${JSON.stringify(value)}\n\n`;

/** A response whose body the test writes to. It breaks when the request is aborted, as fetch does. */
function openStream() {
  let out!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({ start: (controller) => void (out = controller) });
  const encoder = new TextEncoder();
  return {
    answer: (_url: string, init: RequestInit) => {
      init.signal?.addEventListener("abort", () => out.error(new DOMException("aborted", "AbortError")));
      return Promise.resolve(new Response(body, { status: 200 }));
    },
    write: (text: string) => out.enqueue(encoder.encode(text)),
    close: () => out.close(),
    fail: () => out.error(new TypeError("network")),
  };
}

const settle = () => vi.advanceTimersByTimeAsync(0);

describe("followOrder", () => {
  const fetch = vi.fn();
  const check = vi.fn();
  let got: OrderStatus[];
  const follow = () => followOrder(7, (o) => got.push(o.status), check);

  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("window", { localStorage: { getItem: () => "my-token" } });
    vi.stubGlobal("fetch", fetch);
    fetch.mockReset();
    check.mockReset();
    got = [];
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("passes each pushed order on, with the token, and does not poll", async () => {
    const stream = openStream();
    fetch.mockImplementation(stream.answer);
    const stop = follow();
    await settle();
    expect(fetch.mock.calls[0][0]).toBe("/api/orders/7/events");
    expect(fetch.mock.calls[0][1].headers.Authorization).toBe("Bearer my-token");
    stream.write(event(order("PLACED")));
    stream.write(`: keep-alive\n\n${event(order("ACCEPTED"))}`);
    stream.write(event(order("PREPARING", 8))); // another order: ignored
    await vi.advanceTimersByTimeAsync(CHECK_MS * 3);
    expect(got).toEqual(["PLACED", "ACCEPTED"]);
    expect(check).not.toHaveBeenCalled();
    stop();
  });

  it("does not poll after the order is final", async () => {
    const stream = openStream();
    fetch.mockImplementation(stream.answer);
    follow();
    await settle();
    stream.write(event(order("DELIVERED")));
    stream.close();
    await vi.advanceTimersByTimeAsync(CHECK_MS * 3);
    expect(got).toEqual(["DELIVERED"]);
    expect(check).not.toHaveBeenCalled();
  });

  it.each([
    ["the stream cannot open", () => Promise.resolve(new Response("{}", { status: 500 }))],
    ["there is no network", () => Promise.reject(new TypeError("offline"))],
  ])("checks every 3 seconds when %s", async (_, answer) => {
    fetch.mockImplementation(answer);
    check.mockRejectedValueOnce(new Error("once")).mockResolvedValue(order("ACCEPTED"));
    const stop = follow();
    await vi.advanceTimersByTimeAsync(CHECK_MS * 2 + 100);
    expect(check).toHaveBeenCalledTimes(2);
    expect(got).toEqual(["ACCEPTED"]);
    stop();
    await vi.advanceTimersByTimeAsync(CHECK_MS * 3);
    expect(check).toHaveBeenCalledTimes(2);
  });

  it.each(["close", "fail"] as const)("checks every 3 seconds after an early %s", async (how) => {
    const stream = openStream();
    fetch.mockImplementation(stream.answer);
    check.mockResolvedValue(order("PREPARING"));
    const stop = follow();
    await settle();
    stream.write(event(order("PLACED")));
    await settle();
    stream[how]();
    await vi.advanceTimersByTimeAsync(CHECK_MS + 100);
    expect(got).toEqual(["PLACED", "PREPARING"]);
    stop();
  });

  it("checks every 3 seconds when the stream goes silent, and keep-alives prevent that", async () => {
    const stream = openStream();
    fetch.mockImplementation(stream.answer);
    check.mockResolvedValue(order("ACCEPTED"));
    const stop = follow();
    await settle();
    for (let i = 0; i < 6; i++) {
      stream.write(": keep-alive\n\n");
      await vi.advanceTimersByTimeAsync(10_000);
    }
    expect(check).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(SILENCE_MS + CHECK_MS);
    expect(check).toHaveBeenCalled();
    stop();
  });

  it("closes the stream when it is stopped, and then stays quiet", async () => {
    const stream = openStream();
    fetch.mockImplementation(stream.answer);
    const stop = follow();
    await settle();
    stop();
    expect((fetch.mock.calls[0][1].signal as AbortSignal).aborted).toBe(true);
    await vi.advanceTimersByTimeAsync(CHECK_MS * 3);
    expect(got).toEqual([]);
    expect(check).not.toHaveBeenCalled();
  });
});
