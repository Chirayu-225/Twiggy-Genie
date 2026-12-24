"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { errorText } from "@/lib/errors";
import { shareUrl } from "@/lib/group";
import type { Cart } from "@/lib/types";

type Status = { open: boolean; expires_at: string | null };

/** The host's share link. While it is open, the cart is read every 5 seconds to show what friends add. */
export function useGroupOrder(onCart: (cart: Cart) => void, lastOrderId: number | null) {
  const [status, setStatus] = useState<Status>({ open: false, expires_at: null });
  const [url, setUrl] = useState<string | null>(null); // known only until the page is loaded again
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setStatus(await api<Status>("/api/group-order"));
    } catch {
      /* try again at the next tick */
    }
  }, []);

  useEffect(() => {
    api<Status>("/api/group-order")
      .then(setStatus)
      .catch(() => undefined);
  }, [lastOrderId]); // an order closes the link

  useEffect(() => {
    if (!status.open) return;
    const timer = window.setInterval(() => {
      api<Cart>("/api/cart")
        .then(onCart)
        .catch(() => undefined);
      void refresh();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [status.open, onCart, refresh]);

  const run = async (work: () => Promise<void>) => {
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(errorText(e, "That did not work. Try again."));
    }
  };
  const create = () =>
    run(async () => {
      const link = await api<{ token: string; expires_at: string }>("/api/group-order", { method: "POST" });
      setUrl(shareUrl(window.location.origin, link.token));
      setStatus({ open: true, expires_at: link.expires_at });
    });
  const close = () =>
    run(async () => {
      setStatus(await api<Status>("/api/group-order", { method: "DELETE" }));
      setUrl(null);
    });
  return { status, url: status.open ? url : null, error, create, close };
}

export function GroupShare({ group, canShare }: { group: ReturnType<typeof useGroupOrder>; canShare: boolean }) {
  const [copied, setCopied] = useState(false);
  const { status, url, error } = group;
  if (!canShare && !status.open) return null;

  async function copy() {
    if (!url) return;
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
    } catch {
      setCopied(false); // the link is on the screen, so the user can copy it by hand
    }
  }

  return (
    <section aria-labelledby="group-title" className="rounded-lg border border-stone-200 bg-white p-3 text-sm">
      <h2 id="group-title" className="font-semibold">
        Group order
      </h2>
      <p className="mt-1 text-stone-700">
        {status.open && status.expires_at
          ? `Friends can add dishes until ${new Date(status.expires_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}. Only you can order.`
          : "Share a link. Friends can add dishes from this restaurant without an account. Only you can order."}
      </p>
      {url && (
        <div className="mt-2 flex gap-2">
          <label htmlFor="group-url" className="sr-only">
            Share link
          </label>
          <input id="group-url" readOnly value={url} onFocus={(e) => e.target.select()} className="min-w-0 flex-1 rounded border border-stone-300 px-2 py-1" />
          <button type="button" onClick={copy} className="rounded border border-stone-300 px-2 py-1">
            {copied ? "Copied" : "Copy"}
          </button>
        </div>
      )}
      <div className="mt-2 flex gap-2">
        <button
          type="button"
          disabled={!canShare}
          onClick={() => {
            setCopied(false);
            void group.create();
          }}
          className="rounded border border-orange-300 px-2 py-1 hover:bg-orange-50 disabled:opacity-50"
        >
          {status.open ? "New link (the old one stops)" : "Make a share link"}
        </button>
        {status.open && (
          <button type="button" onClick={() => void group.close()} className="rounded border border-stone-300 px-2 py-1">
            Close link
          </button>
        )}
      </div>
      {error && (
        <p role="alert" className="mt-2 text-red-800">
          {error}
        </p>
      )}
    </section>
  );
}
