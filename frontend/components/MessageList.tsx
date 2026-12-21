"use client";

import type { ChatMessage } from "@/lib/chatState";
import { ToolTraceRow } from "./ToolTraceRow";

export function MessageList({ messages }: { messages: ChatMessage[] }) {
  return (
    <ol className="space-y-4" aria-label="Messages">
      {messages.map((m) =>
        m.role === "user" ? (
          <li key={m.id} className="flex justify-end">
            <p className="max-w-[85%] whitespace-pre-wrap rounded-lg bg-orange-700 px-3 py-2 text-white">{m.text}</p>
          </li>
        ) : (
          <li key={m.id} className="max-w-[92%] space-y-2">
            {m.tools.length > 0 && (
              <div className="space-y-1" aria-label="Tool calls">
                {m.tools.map((t) => (
                  <ToolTraceRow key={t.id} trace={t} />
                ))}
              </div>
            )}
            {(m.text || m.streaming) && (
              <p className="whitespace-pre-wrap rounded-lg border border-stone-200 bg-white px-3 py-2" aria-live={m.streaming ? "polite" : "off"}>
                {m.text}
                {m.streaming && (
                  <span aria-hidden="true" className="cursor-blink ml-0.5 text-orange-700">
                    ▍
                  </span>
                )}
              </p>
            )}
            {m.error && (
              <p role="alert" className="rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-red-800">
                {m.error}
              </p>
            )}
          </li>
        ),
      )}
    </ol>
  );
}
