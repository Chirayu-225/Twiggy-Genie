"use client";

import { useEffect, useState } from "react";
import { api, rupees } from "@/lib/api";
import { errorText } from "@/lib/errors";
import type { Cart, Suggestions } from "@/lib/types";
import { cityWeather } from "@/lib/weather";

/** Safe dishes for the time of day and the weather. "Add" uses the normal cart route, which checks the dish again. */
export function SuggestionsPanel({ disabled, onCart }: { disabled: boolean; onCart: (cart: Cart) => void }) {
  const [data, setData] = useState<Suggestions | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      const plain = await api<Suggestions>("/api/suggestions");
      if (!active) return;
      setData(plain);
      const weather = await cityWeather(plain.centre);
      if (!weather || !active) return;
      const query = new URLSearchParams({ temperature_c: String(weather.temperature_c), condition: weather.condition });
      const ranked = await api<Suggestions>(`/api/suggestions?${query}`);
      if (active) setData(ranked);
    }
    load().catch(() => undefined); // suggestions are optional
    return () => {
      active = false;
    };
  }, []);

  if (!data || data.dishes.length === 0) return null;

  async function add(dishId: string, name: string) {
    setBusy(true);
    setNote(null);
    try {
      onCart(await api<Cart>("/api/cart/items", { method: "POST", json: { dish_id: dishId, qty: 1 } }));
      setNote({ ok: true, text: `Added ${name}.` });
    } catch (e) {
      setNote({ ok: false, text: errorText(e, "Could not add the dish.") });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="suggestions-title" className="rounded-lg border border-stone-200 bg-white p-3">
      <h2 id="suggestions-title" className="font-semibold">
        {data.title}
      </h2>
      {data.weather && (
        <p className="text-xs text-stone-600">
          {Math.round(data.weather.temperature_c)}°C, {data.weather.condition}
          {data.weather_note && ` · ${data.weather_note}`}
        </p>
      )}
      <ul className="mt-2 space-y-2">
        {data.dishes.map((dish) => (
          <li key={dish.dish_id} className="flex items-center justify-between gap-2 text-sm">
            <span className="min-w-0">
              <span className="block">{dish.name}</span>
              <span className="block text-xs text-stone-600">
                {dish.restaurant_name} · {rupees(dish.price)} · {dish.rating}★
              </span>
            </span>
            <button
              type="button"
              disabled={disabled || busy}
              onClick={() => add(dish.dish_id, dish.name)}
              className="shrink-0 rounded border border-orange-300 px-2 py-1 hover:bg-orange-50 disabled:opacity-50"
            >
              Add<span className="sr-only"> {dish.name}</span>
            </button>
          </li>
        ))}
      </ul>
      {note && (
        <p role={note.ok ? "status" : "alert"} className={`mt-2 text-sm ${note.ok ? "text-green-800" : "text-red-800"}`}>
          {note.text}
        </p>
      )}
      <p className="mt-2 text-xs text-stone-600">
        Only dishes that fit your diet, allergies and budget.
        {data.weather && (
          <>
            {" "}
            <a href="https://open-meteo.com/" target="_blank" rel="noreferrer" className="underline">
              Weather data by Open-Meteo.com
            </a>
          </>
        )}
      </p>
    </section>
  );
}
