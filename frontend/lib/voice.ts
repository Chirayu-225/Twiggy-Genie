/** Helpers for the browser Web Speech API. The recognised text goes into the message box, never straight to Genie. */

export type VoiceLanguage = "en-IN" | "hi-IN";

type SpeechResult = { readonly [index: number]: { transcript: string }; readonly length: number };
export type SpeechResultList = { readonly [index: number]: SpeechResult; readonly length: number };

/** The part of SpeechRecognition that this app uses. TypeScript has no type for it. */
export type Recognition = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: { results: SpeechResultList }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
};

type SpeechWindow = {
  SpeechRecognition?: new () => Recognition;
  webkitSpeechRecognition?: new () => Recognition; // Chrome, Edge and Safari use this name
  speechSynthesis?: unknown;
  SpeechSynthesisUtterance?: unknown;
};

export function recognitionClass(w: SpeechWindow): (new () => Recognition) | null {
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function canSpeak(w: SpeechWindow): boolean {
  return Boolean(w.speechSynthesis && w.SpeechSynthesisUtterance);
}

/** Everything that was heard so far, as one line. */
export function heardText(results: SpeechResultList): string {
  const parts: string[] = [];
  for (let i = 0; i < results.length; i++) parts.push(results[i][0]?.transcript ?? "");
  return parts.join(" ").replace(/\s+/g, " ").trim();
}

/** Spoken text goes after the text that was typed before. */
export function joinText(typed: string, spoken: string): string {
  return [typed.trim(), spoken].filter(Boolean).join(" ");
}

export function voiceError(code: string): string | null {
  switch (code) {
    case "aborted":
      return null; // stopped on purpose
    case "not-allowed":
    case "service-not-allowed":
      return "The microphone is blocked. Allow it in the browser, or type your message.";
    case "no-speech":
      return "No speech was heard. Try again.";
    case "audio-capture":
      return "No microphone was found.";
    default:
      return "Speech input failed. Type your message.";
  }
}

const MAX_SPOKEN = 600; // characters; a long menu is easier to read than to hear

/** The reply without marks that sound wrong when they are read aloud. */
export function speakable(text: string): string {
  const plain = text
    .replace(/₹\s*(\d[\d,]*)/g, (_, n: string) => `${n.replaceAll(",", "")} rupees`)
    .replace(/[*_`#>|~]+/g, " ")
    .replace(/\p{Extended_Pictographic}|\uFE0F/gu, " ")
    .replace(/^\s*[-•]\s+/gm, "")
    .replace(/\n+/g, ". ")
    .replace(/([.!?:])\s*\./g, "$1")
    .replace(/\s+/g, " ")
    .trim();
  if (plain.length <= MAX_SPOKEN) return plain;
  const cut = plain.slice(0, MAX_SPOKEN);
  return `${cut.slice(0, cut.lastIndexOf(" "))}. The rest is on the screen.`;
}

export function speechLanguage(text: string): VoiceLanguage {
  return /[\u0900-\u097F]/.test(text) ? "hi-IN" : "en-IN";
}
