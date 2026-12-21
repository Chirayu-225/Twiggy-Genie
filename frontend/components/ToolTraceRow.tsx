"use client";

import { useState } from "react";
import { toolLabel, type ToolTrace } from "@/lib/chatState";

/** One tool call: open while it runs, collapsed after. The user can open it again at any time. */
export function ToolTraceRow({ trace }: { trace: ToolTrace }) {
  const running = trace.status === "running";
  const [openedByUser, setOpenedByUser] = useState<boolean | null>(null);
  const open = openedByUser ?? running;
  const failed = trace.status === "error";
  const args = typeof trace.arguments === "string" ? trace.arguments : JSON.stringify(trace.arguments, null, 1);
  return (
    <div className={`rounded border text-sm ${failed ? "border-red-300 bg-red-50" : "border-stone-200 bg-stone-50"}`}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpenedByUser(!open)}
        className="flex w-full items-center gap-2 px-2 py-1 text-left"
      >
        <span aria-hidden="true" className={failed ? "text-red-700" : running ? "text-orange-700" : "text-green-700"}>
          {failed ? "✕" : running ? "…" : "✓"}
        </span>
        <span className={`font-medium ${failed ? "text-red-800" : "text-stone-800"}`}>{toolLabel(trace.name)}</span>
        {failed && trace.code && <span className="rounded bg-red-700 px-1.5 text-xs font-semibold text-white">{trace.code}</span>}
        {!open && trace.summary && <span className="truncate text-stone-600">— {trace.summary}</span>}
        <span className="sr-only">{running ? "running" : failed ? "failed" : "done"}</span>
      </button>
      {open && (
        <div className="space-y-1 border-t border-stone-200 px-2 py-1">
          <div className="text-xs text-stone-600">
            <span className="font-mono">{trace.name}</span> arguments
          </div>
          <pre className="max-h-40 overflow-auto rounded bg-white p-1 font-mono text-xs text-stone-800">{args}</pre>
          {trace.summary && <p className={failed ? "text-red-800" : "text-stone-700"}>{trace.summary}</p>}
        </div>
      )}
    </div>
  );
}
