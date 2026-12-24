/** What a screen says when a request fails. `fallback` names what did not work, for a code with no note. */
import { ApiError } from "./api";
import { knownNote } from "./trace";

export function errorText(error: unknown, fallback: string): string {
  if (!(error instanceof ApiError)) return "Could not reach the server. Try again.";
  const note = knownNote(error.code, error.message);
  if (note) return note.text;
  if (error.status === 401) return "Please log in again.";
  if (error.status === 429) return "Too many requests. Wait a minute.";
  return fallback;
}

export function loginErrorText(error: unknown, mode: "login" | "signup"): string {
  if (error instanceof ApiError && error.status === 401) return "Wrong email or password.";
  if (error instanceof ApiError && error.status === 409) return "That email is already registered. Log in instead.";
  if (error instanceof ApiError && error.status === 422) {
    return mode === "signup"
      ? "Check your details: enter a valid email and a password of at least 8 characters."
      : "Enter a valid email and password.";
  }
  return errorText(error, mode === "signup" ? "Could not create the account. Try again." : "Could not log in. Try again.");
}
