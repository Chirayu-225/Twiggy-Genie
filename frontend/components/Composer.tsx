"use client";

import { useState } from "react";

/** Enter sends, Shift+Enter makes a new line. Disabled while an answer streams; Stop aborts it. */
export function Composer({ streaming, onSend, onStop }: { streaming: boolean; onSend: (text: string) => void; onStop: () => void }) {
  const [text, setText] = useState("");

  function submit() {
    if (!text.trim() || streaming) return;
    onSend(text);
    setText("");
  }

  return (
    <form
      className="flex items-end gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <label htmlFor="message" className="sr-only">
        Message to Genie
      </label>
      <textarea
        id="message"
        rows={2}
        value={text}
        disabled={streaming}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submit();
          }
        }}
        placeholder={streaming ? "Genie is answering…" : "Ask for food, e.g. veg biryani under 300"}
        className="min-h-[44px] flex-1 resize-none rounded-lg border border-stone-300 bg-white px-3 py-2 disabled:bg-stone-100"
      />
      {streaming ? (
        <button type="button" onClick={onStop} className="rounded-lg border border-stone-400 bg-white px-4 py-2 font-medium">
          Stop
        </button>
      ) : (
        <button
          type="submit"
          disabled={!text.trim()}
          className="rounded-lg bg-orange-700 px-4 py-2 font-medium text-white hover:bg-orange-800 disabled:bg-stone-400"
        >
          Send
        </button>
      )}
    </form>
  );
}
