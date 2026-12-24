"use client";

import { useState } from "react";
import { api, ApiError, rupees } from "@/lib/api";
import { whoAdded } from "@/lib/group";
import type { Cart } from "@/lib/types";

/** The live cart. Buttons call the REST cart routes; the reply is the new cart. */
export function CartPanel({ cart, disabled, onChange }: { cart: Cart | null; disabled: boolean; onChange: (cart: Cart) => void }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function change(path: string, method: string, json?: unknown) {
    setBusy(true);
    setError(null);
    try {
      onChange(await api<Cart>(path, { method, json }));
    } catch (e) {
      setError(e instanceof ApiError ? `${e.code}: ${e.message}` : "Could not change the cart.");
    } finally {
      setBusy(false);
    }
  }

  const locked = disabled || busy;
  return (
    <section aria-labelledby="cart-title" className="rounded-lg border border-stone-200 bg-white p-3">
      <div className="flex items-center justify-between">
        <h2 id="cart-title" className="font-semibold">
          Cart
        </h2>
        {cart && cart.items.length > 0 && (
          <button
            type="button"
            disabled={locked}
            onClick={() => change("/api/cart", "DELETE")}
            className="text-sm text-stone-700 underline disabled:opacity-50"
          >
            Clear
          </button>
        )}
      </div>
      {!cart || cart.items.length === 0 ? (
        <p className="mt-2 text-sm text-stone-600">Your cart is empty.</p>
      ) : (
        <>
          <p className="mt-1 text-sm text-stone-700">{cart.restaurant_name}</p>
          <ul className="mt-2 space-y-2">
            {cart.items.map((item) => (
              <li key={item.dish_id} className="text-sm">
                <div className="flex justify-between gap-2">
                  <span>{item.name}</span>
                  <span className="tabular-nums">{rupees(item.line_total)}</span>
                </div>
                {item.added_by && item.added_by.length > 0 && <p className="text-xs text-stone-600">{whoAdded(item, "you")}</p>}
                <div className="mt-1 flex items-center gap-1">
                  <button
                    type="button"
                    aria-label={`One less ${item.name}`}
                    disabled={locked}
                    onClick={() =>
                      item.qty > 1
                        ? change(`/api/cart/items/${item.dish_id}`, "PATCH", { qty: item.qty - 1 })
                        : change(`/api/cart/items/${item.dish_id}`, "DELETE")
                    }
                    className="h-7 w-7 rounded border border-stone-300 disabled:opacity-50"
                  >
                    −
                  </button>
                  <span className="w-8 text-center tabular-nums" aria-label={`Quantity ${item.qty}`}>
                    {item.qty}
                  </span>
                  <button
                    type="button"
                    aria-label={`One more ${item.name}`}
                    disabled={locked || item.qty >= 20}
                    onClick={() => change(`/api/cart/items/${item.dish_id}`, "PATCH", { qty: item.qty + 1 })}
                    className="h-7 w-7 rounded border border-stone-300 disabled:opacity-50"
                  >
                    +
                  </button>
                  <span className="ml-1 text-xs text-stone-600">{rupees(item.price)} each</span>
                  <button
                    type="button"
                    disabled={locked}
                    onClick={() => change(`/api/cart/items/${item.dish_id}`, "DELETE")}
                    className="ml-auto text-xs text-stone-700 underline disabled:opacity-50"
                  >
                    Remove<span className="sr-only"> {item.name}</span>
                  </button>
                </div>
              </li>
            ))}
          </ul>
          <div className="mt-3 flex justify-between border-t border-stone-200 pt-2 font-semibold">
            <span>Total</span>
            <span className="tabular-nums" data-testid="cart-total">
              {rupees(cart.total)}
            </span>
          </div>
        </>
      )}
      {error && (
        <p role="alert" className="mt-2 text-sm text-red-800">
          {error}
        </p>
      )}
    </section>
  );
}
