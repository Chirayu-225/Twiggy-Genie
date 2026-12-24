"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { canSpeak, heardText, recognitionClass, speakable, speechLanguage, voiceError, type Recognition, type VoiceLanguage } from "@/lib/voice";

const never = () => () => undefined;

/** False on the server and in browsers without support, so the buttons are not drawn there. */
function useSupport(check: () => boolean): boolean {
  return useSyncExternalStore(never, check, () => false);
}

/** Speech to text. onText gets everything heard so far, many times while the user speaks. */
export function useSpeechInput(onText: (text: string) => void) {
  const supported = useSupport(() => recognitionClass(window) !== null);
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const current = useRef<Recognition | null>(null);

  /** Stop and drop what is still on its way, so late text cannot appear after a message was sent. */
  const cancel = useCallback(() => {
    const recognition = current.current;
    current.current = null;
    if (recognition) {
      recognition.onresult = recognition.onerror = recognition.onend = null;
      recognition.abort();
    }
    setListening(false);
  }, []);

  const start = useCallback(
    (language: VoiceLanguage) => {
      const Recognizer = recognitionClass(window);
      if (!Recognizer || current.current) return;
      window.speechSynthesis?.cancel(); // or the microphone hears Genie
      const recognition = new Recognizer();
      recognition.lang = language;
      recognition.continuous = false;
      recognition.interimResults = true;
      recognition.onresult = (event) => onText(heardText(event.results));
      recognition.onerror = (event) => setError(voiceError(event.error));
      recognition.onend = () => {
        current.current = null;
        setListening(false);
      };
      setError(null);
      current.current = recognition;
      try {
        recognition.start();
        setListening(true);
      } catch {
        current.current = null;
        setError(voiceError("start"));
      }
    },
    [onText],
  );

  const stop = useCallback(() => current.current?.stop(), []); // keeps the last words

  useEffect(() => () => current.current?.abort(), []);
  return { supported, listening, error, start, stop, cancel };
}

const SPEAK_KEY = "twiggy_speak_replies";

/** Text to speech, off until the user turns it on. */
export function useSpokenReplies() {
  const supported = useSupport(() => canSpeak(window));
  const [on, setOn] = useState(() => {
    try {
      return typeof window !== "undefined" && window.localStorage.getItem(SPEAK_KEY) === "1";
    } catch {
      return false;
    }
  });

  const toggle = useCallback(() => {
    setOn(!on);
    if (on) window.speechSynthesis?.cancel();
    try {
      window.localStorage.setItem(SPEAK_KEY, on ? "0" : "1");
    } catch {
      /* the choice lasts until the page closes */
    }
  }, [on]);

  const speak = useCallback(
    (text: string) => {
      const spoken = speakable(text);
      if (!on || !supported || !spoken) return;
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(spoken);
      utterance.lang = speechLanguage(text);
      window.speechSynthesis.speak(utterance);
    },
    [on, supported],
  );

  const silence = useCallback(() => window.speechSynthesis?.cancel(), []);
  useEffect(() => () => window.speechSynthesis?.cancel(), []);
  return { supported, on, toggle, speak, silence };
}
