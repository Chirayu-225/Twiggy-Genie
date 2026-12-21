"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError, tokenStore } from "@/lib/api";

type Mode = "login" | "signup";

function message(error: unknown, mode: Mode): string {
  if (!(error instanceof ApiError)) return "Could not reach the server. Try again.";
  if (error.status === 401) return "Wrong email or password.";
  if (error.status === 409) return "That email is already registered. Log in instead.";
  if (error.status === 422) return mode === "signup" ? `Check your details: ${error.message}` : "Enter a valid email and password.";
  return error.message;
}

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { token } = await api<{ token: string }>(`/api/auth/${mode}`, {
        method: "POST",
        json: { email, password },
        redirectOn401: false,
      });
      tokenStore.set(token);
      router.replace("/chat");
    } catch (err) {
      setError(message(err, mode));
      setBusy(false);
    }
  }

  const tab = (value: Mode, label: string) => (
    <button
      type="button"
      role="tab"
      id={`tab-${value}`}
      aria-selected={mode === value}
      aria-controls="auth-form"
      onClick={() => {
        setMode(value);
        setError(null);
      }}
      className={`flex-1 border-b-2 py-2 font-medium ${mode === value ? "border-orange-700 text-orange-800" : "border-transparent text-stone-700"}`}
    >
      {label}
    </button>
  );

  return (
    <main className="mx-auto mt-12 max-w-sm px-4">
      <h1 className="text-center text-2xl font-bold text-orange-800">Twiggy Genie</h1>
      <div role="tablist" aria-label="Log in or sign up" className="mt-6 flex">
        {tab("login", "Log in")}
        {tab("signup", "Sign up")}
      </div>
      <form id="auth-form" role="tabpanel" aria-labelledby={`tab-${mode}`} onSubmit={submit} className="mt-4 space-y-3">
        <div>
          <label htmlFor="email" className="block text-sm font-medium">
            Email
          </label>
          <input
            id="email"
            type="email"
            required
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="mt-1 w-full rounded border border-stone-300 px-3 py-2"
          />
        </div>
        <div>
          <label htmlFor="password" className="block text-sm font-medium">
            Password
          </label>
          <input
            id="password"
            type="password"
            required
            minLength={mode === "signup" ? 8 : undefined}
            autoComplete={mode === "signup" ? "new-password" : "current-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            aria-describedby={mode === "signup" ? "password-hint" : undefined}
            className="mt-1 w-full rounded border border-stone-300 px-3 py-2"
          />
          {mode === "signup" && (
            <p id="password-hint" className="mt-1 text-xs text-stone-600">
              At least 8 characters.
            </p>
          )}
        </div>
        {error && (
          <p role="alert" className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={busy}
          className="w-full rounded bg-orange-700 py-2 font-medium text-white hover:bg-orange-800 disabled:bg-stone-400"
        >
          {busy ? "Please wait…" : mode === "login" ? "Log in" : "Create account"}
        </button>
      </form>
    </main>
  );
}
