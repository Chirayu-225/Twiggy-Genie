const TOKEN_KEY = "twiggy_token";

export const tokenStore = {
  get(): string | null {
    try {
      return window.localStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  },
  set(token: string): void {
    window.localStorage.setItem(TOKEN_KEY, token);
  },
  clear(): void {
    try {
      window.localStorage.removeItem(TOKEN_KEY);
    } catch {
      /* storage unavailable */
    }
  },
};

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

type Detail = string | { code?: string; message?: string } | { msg: string; loc?: unknown[] }[];

/** The API's error body as (code, message). Handles FastAPI 422 lists and our {code, message}. */
export function readError(status: number, body: unknown): ApiError {
  const detail = (body as { detail?: Detail } | null)?.detail;
  if (Array.isArray(detail)) {
    const messages = detail.map((d) => d.msg.replace(/^Value error, /, ""));
    return new ApiError(status, "VALIDATION_ERROR", messages.join(". "));
  }
  if (detail && typeof detail === "object") {
    return new ApiError(status, detail.code ?? `HTTP_${status}`, detail.message ?? "Request failed");
  }
  return new ApiError(status, `HTTP_${status}`, typeof detail === "string" ? detail : "Request failed");
}

export function goToLogin(): void {
  tokenStore.clear();
  // A full page load on purpose: it drops every piece of the old user's state in memory.
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination
  window.location.assign("/login");
}

type Options = { method?: string; json?: unknown; redirectOn401?: boolean; signal?: AbortSignal };

/** Calls the API on the same origin. A 401 clears the token and opens the login page. */
export async function api<T>(path: string, options: Options = {}): Promise<T> {
  const { method = "GET", json, redirectOn401 = true, signal } = options;
  const headers: Record<string, string> = {};
  const token = tokenStore.get();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (json !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    method,
    headers,
    body: json === undefined ? undefined : JSON.stringify(json),
    signal,
  });
  if (response.status === 401 && redirectOn401) {
    goToLogin();
    throw new ApiError(401, "UNAUTHORIZED", "Please log in again.");
  }
  if (response.status === 204) return undefined as T;
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) throw readError(response.status, body);
  return body as T;
}

export function rupees(amount: number): string {
  return `₹${amount.toLocaleString("en-IN")}`;
}
