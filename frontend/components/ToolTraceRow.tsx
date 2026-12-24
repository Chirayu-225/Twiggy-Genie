"use client";

import { useState } from "react";
import { toolLabel, type ToolTrace } from "@/lib/chatState";
import { traceNote } from "@/lib/trace";

const BOX = { none: "border-stone-200 bg-stone-50", amber: "border-amber-300 bg-amber-50", red: "border-red-300 bg-red-50" };
const INK = { amber: "text-amber-900", red: "text-red-800" };

/** One tool call: open while it runs, collapsed after. The user can open it again at any time. */
export function ToolTraceRow({ trace }: { trace: ToolTrace }) {
  const running = trace.status === "running";
  const [openedByUser, setOpenedByUser] = useState<boolean | null>(null);
  const open = openedByUser ?? running;
  const note = trace.status === "error" ? traceNote(trace.code, trace.summary) : null;
  const tone = note ? (note.stop ? "amber" : "red") : null;
  const text = note?.text ?? trace.summary; // never the error text: it is written for the model
  const args = typeof trace.arguments === "string" ? trace.arguments : JSON.stringify(trace.arguments, null, 1);
  return (
    <div className={`rounded border text-sm ${BOX[tone ?? "none"]}`}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpenedByUser(!open)}
        className="flex w-full flex-wrap items-center gap-x-2 px-2 py-1 text-left"
      >
        <span aria-hidden="true" className={tone ? INK[tone] : running ? "text-orange-700" : "text-green-700"}>
          {tone === "red" ? "✕" : tone === "amber" ? "!" : running ? "…" : "✓"}
        </span>
        <span className={`shrink-0 whitespace-nowrap font-medium ${tone ? INK[tone] : "text-stone-800"}`}>{toolLabel(trace.name)}</span>
        {note ? (
          <span className={`min-w-[12rem] flex-1 ${INK[tone ?? "red"]}`}>— {note.text}</span>
        ) : (
          !open && trace.summary && <span className="min-w-0 flex-1 truncate text-stone-600">— {trace.summary}</span>
        )}
        <span className="sr-only">{running ? "running" : tone === "red" ? "failed" : tone ? "waiting" : "done"}</span>
      </button>
      {open && (
        <div className="space-y-1 border-t border-stone-200 px-2 py-1">
          <div className="text-xs text-stone-600">
            <span className="font-mono">{trace.name}</span> arguments
          </div>
          <pre className="max-h-40 overflow-auto rounded bg-white p-1 font-mono text-xs text-stone-800">{args}</pre>
          {text && <p className={tone ? INK[tone] : "text-stone-700"}>{text}</p>}
        </div>
      )}
    </div>
  );
}
