"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, rupees } from "@/lib/api";
import type { Order } from "@/lib/types";
import { AppHeader } from "./AppHeader";
import { OrderCard } from "./OrderCard";
import { useRequireLogin } from "./useAuth";

export function OrdersScreen() {
  useRequireLogin();
  const params = useSearchParams();
  const selected = Number(params.get("o")) || null;
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Order[]>("/api/orders")
      .then(setOrders)
      .catch(() => setError("Could not load your orders."));
  }, []);

  const onChange = useCallback((order: Order) => {
    setOrders((list) => list?.map((o) => (o.id === order.id ? order : o)) ?? null);
  }, []);

  const current = orders?.find((o) => o.id === selected) ?? null;
  return (
    <div className="min-h-full">
      <AppHeader />
      <main className="mx-auto max-w-2xl p-4">
        <h1 className="text-xl font-semibold">Orders</h1>
        {error && (
          <p role="alert" className="mt-2 text-red-800">
            {error}
          </p>
        )}
        {current && (
          <div className="mt-4">
            <Link href="/orders" className="text-sm text-orange-800 underline">
              ← All orders
            </Link>
            <div className="mt-2">
              <OrderCard order={current} onChange={onChange} />
            </div>
          </div>
        )}
        {!current && orders && orders.length === 0 && <p className="mt-4 text-stone-700">No orders yet.</p>}
        {!current && orders && orders.length > 0 && (
          <ul className="mt-4 divide-y divide-stone-200 rounded-lg border border-stone-200 bg-white">
            {orders.map((o) => (
              <li key={o.id}>
                <Link href={`/orders?o=${o.id}`} className="flex items-center justify-between gap-2 px-3 py-2 hover:bg-stone-50">
                  <span>
                    <span className="font-medium">#{o.id}</span> {o.restaurant_name}
                    <span className="block text-xs text-stone-600">{new Date(o.placed_at).toLocaleString("en-IN")}</span>
                  </span>
                  <span className="text-right text-sm">
                    <span className={o.status === "CANCELLED" ? "text-red-800" : "text-stone-800"}>{o.status.replaceAll("_", " ").toLowerCase()}</span>
                    <span className="block tabular-nums">{rupees(o.total)}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
        {!orders && !error && <p className="mt-4">Loading…</p>}
      </main>
    </div>
  );
}
