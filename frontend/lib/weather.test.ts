import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cityWeather, condition, KEEP_MS, readWeather } from "./weather";

const PUNE = { latitude: 18.52, longitude: 73.86 };
const reply = (temperature_2m: unknown, weather_code: unknown) => ({ current: { temperature_2m, weather_code } });

describe("weather", () => {
  const fetch = vi.fn();

  beforeEach(() => {
    const store = new Map<string, string>();
    vi.stubGlobal("window", {
      localStorage: { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => store.set(k, v) },
    });
    vi.stubGlobal("fetch", fetch);
    fetch.mockReset();
  });
  afterEach(() => vi.unstubAllGlobals());

  it.each([[0, "clear"], [1, "clear"], [3, "cloudy"], [45, "cloudy"], [51, "rain"], [63, "rain"], [73, "snow"],
    [81, "rain"], [86, "snow"], [95, "rain"]])("reads code %i as %s", (code, word) => {
    expect(condition(code as number)).toBe(word);
  });

  it.each([null, {}, reply("27", 0), reply(Number.NaN, 0), reply(99, 0), reply(27, "0"), reply(27, 1.5), reply(27, 200)])(
    "refuses the reply %j",
    (body) => expect(readWeather(body)).toBeNull(),
  );

  it("sends only the city centre and keeps the result for 15 minutes", async () => {
    fetch.mockImplementation(async () => new Response(JSON.stringify(reply(27.4, 61))));
    const want = { temperature_c: 27.4, condition: "rain" };
    expect(await cityWeather(PUNE, 1000)).toEqual(want);
    expect(await cityWeather(PUNE, 999 + KEEP_MS)).toEqual(want);
    expect(fetch).toHaveBeenCalledTimes(1);
    const [url, options] = fetch.mock.calls[0];
    expect(Object.fromEntries(new URL(url).searchParams)).toEqual({
      latitude: "18.52", longitude: "73.86", current: "temperature_2m,weather_code",
    });
    expect(options).toMatchObject({ credentials: "omit", referrerPolicy: "no-referrer" });
    expect(options.signal).toBeInstanceOf(AbortSignal);
    await cityWeather(PUNE, 1001 + KEEP_MS);
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["a network error", () => Promise.reject(new TypeError("offline"))],
    ["a rate limit", () => Promise.resolve(new Response("{}", { status: 429 }))],
    ["a reply that is not JSON", () => Promise.resolve(new Response("<html>"))],
  ])("gives null on %s and does not keep it", async (_, answer) => {
    fetch.mockImplementation(answer);
    expect(await cityWeather(PUNE, 0)).toBeNull();
    expect(await cityWeather(PUNE, 1)).toBeNull();
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("works without storage", async () => {
    vi.stubGlobal("window", {});
    fetch.mockResolvedValue(new Response(JSON.stringify(reply(10, 0))));
    expect(await cityWeather(PUNE, 0)).toEqual({ temperature_c: 10, condition: "clear" });
  });
});
