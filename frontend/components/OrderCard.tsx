"use client";

import { useEffect, useState } from "react";
import { api, rupees } from "@/lib/api";
import { errorText } from "@/lib/errors";
import { whoAdded } from "@/lib/group";
import type { Order, OrderStatus } from "@/lib/types";

const STEPS: OrderStatus[] = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const LABELS: Record<OrderStatus, string> = {
  PLACED: "Placed",
  ACCEPTED: "Accepted",
  PREPARING: "Preparing",
  OUT_FOR_DELIVERY: "Out for delivery",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
};
const FINAL: OrderStatus[] = ["DELIVERED", "CANCELLED"];

/** An order with live status: polls every 3 seconds until it is delivered or cancelled. */
export function OrderCard({ order, onChange }: { order: Order; onChange: (order: Order) => void }) {
  const [error, setError] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const done = FINAL.includes(order.status);

  useEffect(() => {
    if (done) return;
    const timer = window.setInterval(async () => {
      try {
        onChange(await api<Order>(`/api/orders/${order.id}`));
      } catch {
        /* try again on the next tick */
      }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [order.id, done, onChange]);

  async function cancel() {
    setCancelling(true);
    setError(null);
    try {
      onChange(await api<Order>(`/api/orders/${order.id}/cancel`, { method: "POST" }));
    } catch (e) {
      setError(errorText(e, "Could not cancel the order."));
    } finally {
      setCancelling(false);
    }
  }

  const step = STEPS.indexOf(order.status);
  const percent = order.status === "CANCELLED" ? 100 : ((step + 1) / STEPS.length) * 100;
  return (
    <section aria-labelledby={`order-${order.id}`} className="rounded-lg border border-stone-200 bg-white p-3">
      <h2 id={`order-${order.id}`} className="font-semibold">
        Order #{order.id} · {order.restaurant_name}
      </h2>
      <p className="mt-1 text-sm" aria-live="polite">
        Status: <strong className={order.status === "CANCELLED" ? "text-red-800" : "text-green-800"}>{LABELS[order.status]}</strong>
        {!done && <span className="text-stone-600"> · about {order.eta_minutes} min</span>}
      </p>
      <div
        role="progressbar"
        aria-label="Order progress"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(percent)}
        className="mt-2 h-2 overflow-hidden rounded bg-stone-200"
      >
        <div
          className={`h-full ${order.status === "CANCELLED" ? "bg-red-600" : "bg-green-600"} transition-all`}
          style={{ width: `${percent}%` }}
        />
      </div>
      <ul className="mt-2 space-y-1 text-sm">
        {order.items.map((item) => (
          <li key={item.dish_id} className="flex justify-between gap-2">
            <span>
              {item.qty} × {item.name}
              {item.added_by && item.added_by.length > 0 && (
                <span className="block text-xs text-stone-600">{whoAdded(item, "you")}</span>
              )}
            </span>
            <span className="tabular-nums">{rupees(item.line_total)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-1 text-right font-semibold tabular-nums">{rupees(order.total)}</p>
      {order.delivery_address && (
        <p className="mt-1 whitespace-pre-line break-words text-sm text-stone-700">Deliver to: {order.delivery_address}</p>
      )}
      {order.can_cancel && (
        <button
          type="button"
          onClick={cancel}
          disabled={cancelling}
          className="mt-2 rounded border border-red-300 px-3 py-1 text-sm text-red-800 hover:bg-red-50 disabled:opacity-50"
        >
          Cancel order
        </button>
      )}
      {error && (
        <p role="alert" className="mt-2 text-sm text-red-800">
          {error}
        </p>
      )}
    </section>
  );
}
