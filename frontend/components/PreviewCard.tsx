"use client";

import { rupees } from "@/lib/api";
import { whoAdded } from "@/lib/group";
import type { Preview } from "@/lib/types";
import { useNow } from "./useNow";

/** The order preview. "Yes" sends a normal chat message; it never places the order itself. */
export function PreviewCard({
  preview,
  stale,
  busy,
  onYes,
  onCancel,
}: {
  preview: Preview;
  stale: boolean;
  busy: boolean;
  onYes: (message: string) => void;
  onCancel: () => void;
}) {
  const now = useNow();
  const left = Math.max(0, Math.floor((Date.parse(preview.expires_at) - now) / 1000));
  const expired = left === 0;
  const blocked = expired || stale;
  const extra = preview.requires_extra_confirmation;
  return (
    <section aria-labelledby="preview-title" className="rounded-lg border-2 border-orange-300 bg-orange-50 p-3">
      <h2 id="preview-title" className="font-semibold">
        Order preview · {preview.restaurant_name}
      </h2>
      <ul className="mt-2 space-y-1 text-sm">
        {preview.items.map((item) => (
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
      <div className="mt-2 flex justify-between border-t border-orange-200 pt-2 font-semibold">
        <span>Total</span>
        <span className="tabular-nums">{rupees(preview.total)}</span>
      </div>
      <p className="text-sm text-stone-700">Delivery in about {preview.eta_minutes} minutes</p>
      {preview.delivery_address && (
        <p className="whitespace-pre-line break-words text-sm text-stone-700">Deliver to: {preview.delivery_address}</p>
      )}
      {preview.warnings.length > 0 && (
        <ul className="mt-2 space-y-1 text-sm font-medium text-amber-900">
          {preview.warnings.map((w) => (
            <li key={w}>⚠ {w}</li>
          ))}
        </ul>
      )}
      {extra && <p className="mt-2 text-sm text-stone-700">Genie asks for a second yes before it places this order.</p>}
      <p className="mt-2 text-sm text-stone-700" aria-live="polite">
        {stale
          ? "The cart changed after this preview. Ask Genie for a new preview."
          : expired
            ? "This preview has expired. Ask Genie for a new one."
            : `Valid for ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`}
      </p>
      <div className="mt-3 flex gap-2">
        <button
          type="button"
          disabled={blocked || busy}
          onClick={() => onYes(extra ? "yes, I confirm the total" : "yes")}
          className="rounded bg-orange-700 px-3 py-1.5 font-medium text-white hover:bg-orange-800 disabled:bg-stone-400"
        >
          {extra ? "Yes, I confirm the total" : "Yes, place order"}
        </button>
        <button type="button" onClick={onCancel} className="rounded border border-stone-300 bg-white px-3 py-1.5">
          Cancel
        </button>
      </div>
    </section>
  );
}
