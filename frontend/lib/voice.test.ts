import { describe, expect, it } from "vitest";
import { canSpeak, heardText, joinText, recognitionClass, speakable, speechLanguage, voiceError, type Recognition } from "./voice";

const results = (...parts: string[]) => {
  const list = parts.map((transcript) => ({ 0: { transcript }, length: 1 }));
  return Object.assign({ length: list.length }, list);
};

describe("browser support", () => {
  class Fake {}
  const cls = Fake as unknown as new () => Recognition;
  it("finds both names of speech recognition, or nothing", () => {
    expect(recognitionClass({ SpeechRecognition: cls })).toBe(cls);
    expect(recognitionClass({ webkitSpeechRecognition: cls })).toBe(cls);
    expect(recognitionClass({})).toBeNull();
  });
  it("needs both parts of speech output", () => {
    expect(canSpeak({ speechSynthesis: {}, SpeechSynthesisUtterance: Fake })).toBe(true);
    expect(canSpeak({ speechSynthesis: {} })).toBe(false);
    expect(canSpeak({})).toBe(false);
  });
});

describe("speech input", () => {
  it("joins the pieces that were heard", () => {
    expect(heardText(results("veg biryani ", " under 300"))).toBe("veg biryani under 300");
    expect(heardText(results())).toBe("");
  });
  it("keeps the text that was typed before", () => {
    expect(joinText("two dosas ", "and a coffee")).toBe("two dosas and a coffee");
    expect(joinText("", "yes")).toBe("yes");
    expect(joinText("yes", "")).toBe("yes");
  });
  it("explains errors, but not a stop on purpose", () => {
    expect(voiceError("not-allowed")).toMatch(/blocked/);
    expect(voiceError("no-speech")).toMatch(/No speech/);
    expect(voiceError("network")).toMatch(/Type your message/);
    expect(voiceError("aborted")).toBeNull();
  });
});

describe("spoken replies", () => {
  it("reads prices and lists in a natural way", () => {
    expect(speakable("**Masala Dosa** (₹1,343) 😋\n- Total: ₹343\n\nShall I order?")).toBe(
      "Masala Dosa (1343 rupees) . Total: 343 rupees. Shall I order?",
    );
  });
  it("cuts a long reply at a word", () => {
    const spoken = speakable("dosa ".repeat(400));
    expect(spoken.length).toBeLessThan(640);
    expect(spoken).toMatch(/dosa\. The rest is on the screen\.$/);
  });
  it("picks the voice by the script", () => {
    expect(speechLanguage("क्या मैं ऑर्डर कर दूँ?")).toBe("hi-IN");
    expect(speechLanguage("Order kar doon?")).toBe("en-IN");
  });
});
