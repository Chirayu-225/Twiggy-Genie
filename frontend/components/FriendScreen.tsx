"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { ApiError, rupees } from "@/lib/api";
import { errorText } from "@/lib/errors";
import { groupApi, tokenFromHash, whoAdded } from "@/lib/group";
import { ALLERGENS, type GroupView } from "@/lib/types";

const onHash = (changed: () => void) => {
  window.addEventListener("hashchange", changed);
  return () => window.removeEventListener("hashchange", changed);
};

/** The page behind a share link: see the cart and add dishes. No login, no preview, no order. */
export function FriendScreen() {
  const hash = useSyncExternalStore(onHash, () => window.location.hash, () => null);
  const token = hash === null ? null : tokenFromHash(hash);
  const [view, setView] = useState<GroupView | null>(null);
  const [ended, setEnded] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (!token) return;
    let stopped = false;
    const load = () =>
      groupApi(token)
        .then((v) => !stopped && setView(v))
        .catch((e) => {
          if (!stopped && e instanceof ApiError && e.status === 404) {
            setEnded(errorText(e, "This link does not work."));
            window.clearInterval(timer);
          }
        });
    const timer = window.setInterval(load, 10_000);
    void load();
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [token]);

  if (hash === null) return <p className="p-6">Loading…</p>;
  if (!token || ended) {
    return (
      <main className="mx-auto max-w-md p-6">
        <h1 className="text-xl font-semibold">Group order</h1>
        <p role="alert" className="mt-2">
          {ended ?? "This link is not complete. Ask your friend to send it again."}
        </p>
      </main>
    );
  }

  async function add(dishId: string, dishName: string) {
    if (!token) return;
    setBusy(true);
    setNote(null);
    try {
      setView(await groupApi(token, { dish_id: dishId, qty: 1, name, allergens }));
      setNote({ ok: true, text: `Added ${dishName}.` });
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) setEnded(errorText(e, "This link does not work."));
      setNote({ ok: false, text: errorText(e, "Could not add the dish.") });
    } finally {
      setBusy(false);
    }
  }

  const dishes = view?.dishes.filter((d) => !d.allergens.some((a) => allergens.includes(a))) ?? [];
  return (
    <main className="mx-auto max-w-2xl space-y-4 p-4">
      <header>
        <h1 className="text-xl font-semibold">Group order{view?.restaurant_name && ` · ${view.restaurant_name}`}</h1>
        <p className="text-sm text-stone-700">Add what you want. The friend who sent this link checks the cart and places the order.</p>
      </header>
      {!view ? (
        <p>Loading…</p>
      ) : (
        <>
          <section aria-label="About you" className="rounded-lg border border-stone-200 bg-white p-3">
            <label htmlFor="friend-name" className="block text-sm font-medium">
              Your name
            </label>
            <input
              id="friend-name"
              value={name}
              maxLength={24}
              onChange={(e) => setName(e.target.value)}
              className="mt-1 w-full rounded border border-stone-300 px-3 py-2"
            />
            <fieldset className="mt-3">
              <legend className="text-sm font-medium">Your allergies</legend>
              <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
                {ALLERGENS.map((a) => (
                  <label key={a} className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={allergens.includes(a)}
                      onChange={(e) => setAllergens(e.target.checked ? [...allergens, a] : allergens.filter((x) => x !== a))}
                    />
                    {a.replace("_", " ")}
                  </label>
                ))}
              </div>
            </fieldset>
          </section>

          <section aria-labelledby="group-cart" className="rounded-lg border border-stone-200 bg-white p-3">
            <h2 id="group-cart" className="font-semibold">
              Cart
            </h2>
            {view.items.length === 0 && <p className="mt-1 text-sm">The cart is empty now. Your friend must add the first dish.</p>}
            <ul className="mt-1 space-y-1 text-sm">
              {view.items.map((item) => (
                <li key={item.dish_id}>
                  <span className="flex justify-between gap-2">
                    <span>
                      {item.qty} × {item.name}
                    </span>
                    <span className="tabular-nums">{rupees(item.line_total)}</span>
                  </span>
                  <span className="block text-xs text-stone-600">{whoAdded(item, "the host")}</span>
                </li>
              ))}
            </ul>
            <p className="mt-2 flex justify-between border-t border-stone-200 pt-2 font-semibold">
              <span>Total</span>
              <span className="tabular-nums">{rupees(view.total)}</span>
            </p>
          </section>

          <p className="min-h-5 text-sm" role={note && !note.ok ? "alert" : "status"}>
            <span className={note?.ok ? "text-green-800" : "text-red-800"}>{note?.text}</span>
            {!note && !name.trim() && <span className="text-stone-700">Enter your name to add a dish.</span>}
          </p>

          {allergens.length > 0 && view.dishes.length > 0 && dishes.length === 0 && (
            <p role="status" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
              No dishes here are safe for the allergies you selected.
            </p>
          )}

          {dishes.length > 0 && (
            <section aria-labelledby="group-menu" className="rounded-lg border border-stone-200 bg-white p-3">
              <h2 id="group-menu" className="font-semibold">
                Dishes you can add
              </h2>
              <ul className="mt-2 divide-y divide-stone-200">
                {dishes.map((dish) => (
                  <li key={dish.id} className="flex items-center justify-between gap-2 py-2 text-sm">
                    <span>
                      {dish.name}
                      <span className="block text-xs text-stone-600">
                        {rupees(dish.price)} · {dish.veg_type}
                        {dish.allergens.length > 0 && ` · contains ${dish.allergens.join(", ").replaceAll("_", " ")}`}
                      </span>
                    </span>
                    <button
                      type="button"
                      disabled={busy || !name.trim()}
                      onClick={() => add(dish.id, dish.name)}
                      className="shrink-0 rounded border border-orange-300 px-3 py-1 hover:bg-orange-50 disabled:opacity-50"
                    >
                      Add<span className="sr-only"> {dish.name}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </main>
  );
}
