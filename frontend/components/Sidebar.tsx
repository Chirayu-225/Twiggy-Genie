"use client";

import type { ConversationSummary } from "@/lib/types";

export function Sidebar({
  conversations,
  activeId,
  disabled,
  onNew,
  onOpen,
  onDelete,
}: {
  conversations: ConversationSummary[];
  activeId: number | null;
  disabled: boolean;
  onNew: () => void;
  onOpen: (id: number) => void;
  onDelete: (id: number) => void;
}) {
  return (
    <nav aria-label="Conversations" className="flex h-full flex-col gap-2 p-3">
      <button
        type="button"
        onClick={onNew}
        disabled={disabled}
        className="rounded-lg bg-orange-700 px-3 py-2 font-medium text-white hover:bg-orange-800 disabled:bg-stone-400"
      >
        New chat
      </button>
      <ul className="flex-1 space-y-1 overflow-y-auto">
        {conversations.length === 0 && <li className="text-sm text-stone-600">No chats yet.</li>}
        {conversations.map((c) => (
          <li key={c.id} className="group flex items-center gap-1">
            <button
              type="button"
              disabled={disabled}
              onClick={() => onOpen(c.id)}
              aria-current={c.id === activeId ? "true" : undefined}
              className={`flex-1 truncate rounded px-2 py-1.5 text-left text-sm disabled:opacity-60 ${c.id === activeId ? "bg-orange-100 font-medium" : "hover:bg-stone-100"}`}
            >
              {c.title}
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={() => onDelete(c.id)}
              aria-label={`Delete chat: ${c.title}`}
              className="rounded px-1.5 py-1 text-stone-600 hover:bg-red-50 hover:text-red-800 disabled:opacity-60"
            >
              ✕
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}
