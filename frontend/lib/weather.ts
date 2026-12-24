/**
 * Current weather from Open-Meteo, asked by the browser: free, no key. The app works without it.
 *
 * Only the centre of the city is sent, never the user's address or location. A failure gives null.
 */

export type Weather = { temperature_c: number; condition: "clear" | "cloudy" | "rain" | "snow" };
export type Centre = { latitude: number; longitude: number };

const URL_BASE = "https://api.open-meteo.com/v1/forecast";
export const TIMEOUT_MS = 2500;
export const KEEP_MS = 15 * 60 * 1000;

/** The WMO weather code in one word. Drizzle, showers and thunderstorms count as rain. */
export function condition(code: number): Weather["condition"] {
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return "snow";
  if (code >= 51) return "rain";
  return code <= 1 ? "clear" : "cloudy";
}

/** The weather in an Open-Meteo reply, or null. The limits are the ones the API accepts. */
export function readWeather(body: unknown): Weather | null {
  const now = (body as { current?: { temperature_2m?: unknown; weather_code?: unknown } } | null)?.current;
  const temperature = now?.temperature_2m;
  const code = now?.weather_code;
  if (typeof temperature !== "number" || !(temperature >= -60 && temperature <= 60)) return null;
  if (typeof code !== "number" || !Number.isInteger(code) || code < 0 || code > 99) return null;
  return { temperature_c: temperature, condition: condition(code) };
}

type Kept = { until: number; weather: Weather };

function readKept(key: string, now: number): Weather | null {
  try {
    const kept = JSON.parse(window.localStorage.getItem(key) ?? "null") as Kept | null;
    if (!kept || !(kept.until > now && kept.until <= now + KEEP_MS)) return null;
    return kept.weather;
  } catch {
    return null; // no storage, or not our value
  }
}

function keep(key: string, kept: Kept): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(kept));
  } catch {
    /* storage unavailable */
  }
}

export async function cityWeather(centre: Centre, now: number = Date.now()): Promise<Weather | null> {
  const latitude = centre.latitude.toFixed(2);
  const longitude = centre.longitude.toFixed(2);
  const key = `twiggy_weather:${latitude},${longitude}`;
  const kept = readKept(key, now);
  if (kept) return kept;
  const query = new URLSearchParams({ latitude, longitude, current: "temperature_2m,weather_code" });
  try {
    const response = await fetch(`${URL_BASE}?${query}`, {
      credentials: "omit",
      referrerPolicy: "no-referrer",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (!response.ok) return null;
    const weather = readWeather(await response.json());
    if (weather) keep(key, { until: now + KEEP_MS, weather });
    return weather;
  } catch {
    return null; // network, timeout or a reply that is not JSON
  }
}
