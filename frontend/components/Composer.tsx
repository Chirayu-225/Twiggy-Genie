"use client";

import { useCallback, useRef, useState } from "react";
import { joinText, type VoiceLanguage } from "@/lib/voice";
import { useSpeechInput } from "./useVoice";

/** Enter sends, Shift+Enter makes a new line. Disabled while an answer streams; Stop aborts it.
 *  Speech fills the box. The user reads it and sends it, so voice uses the same route and checks as typing. */
export function Composer({ streaming, onSend, onStop }: { streaming: boolean; onSend: (text: string) => void; onStop: () => void }) {
  const [text, setText] = useState("");
  const [language, setLanguage] = useState<VoiceLanguage>("en-IN");
  const typed = useRef(""); // the text in the box when the microphone started
  const onHeard = useCallback((heard: string) => setText(joinText(typed.current, heard)), []);
  const voice = useSpeechInput(onHeard);

  function submit() {
    if (!text.trim() || streaming) return;
    voice.cancel();
    onSend(text);
    setText("");
  }

  function toggleMicrophone() {
    if (voice.listening) {
      voice.stop();
    } else {
      typed.current = text;
      voice.start(language);
    }
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <div className="flex items-end gap-2">
        <label htmlFor="message" className="sr-only">
          Message to Genie
        </label>
        <textarea
          id="message"
          rows={2}
          value={text}
          disabled={streaming}
          onChange={(e) => {
            voice.cancel(); // typing wins over speech
            setText(e.target.value);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
          placeholder={streaming ? "Genie is answering…" : "Ask for food, e.g. veg biryani under 300"}
          className="min-h-[44px] min-w-0 flex-1 resize-none rounded-lg border border-stone-300 bg-white px-3 py-2 disabled:bg-stone-100"
        />
        {voice.supported && !streaming && (
          <button
            type="button"
            onClick={toggleMicrophone}
            aria-pressed={voice.listening}
            className={`rounded-lg border px-3 py-2 font-medium ${voice.listening ? "border-red-700 bg-red-50 text-red-800" : "border-stone-400 bg-white"}`}
          >
            {voice.listening ? "Done" : "Speak"}
          </button>
        )}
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
      </div>
      {voice.supported && (
        <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-stone-600">
          <label>
            Speech language{" "}
            <select
              value={language}
              disabled={voice.listening}
              onChange={(e) => setLanguage(e.target.value as VoiceLanguage)}
              className="rounded border border-stone-300 bg-white px-1"
            >
              <option value="en-IN">English / Hinglish</option>
              <option value="hi-IN">Hindi</option>
            </select>
          </label>
          <span role="status">
            {voice.error ?? (voice.listening ? "Listening. Your words appear in the box. Check them, then press Send." : "")}
          </span>
        </p>
      )}
    </form>
  );
}
