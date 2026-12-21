"use client";

import { Suspense } from "react";
import { OrdersScreen } from "@/components/OrdersScreen";

export default function OrdersPage() {
  return (
    <Suspense fallback={<p className="p-6">Loading…</p>}>
      <OrdersScreen />
    </Suspense>
  );
}
