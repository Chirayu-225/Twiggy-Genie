import { readError } from "./api";
import type { CartLine, GroupView } from "./types";

/** "Asha × 2, you × 1": who added a dish. `own` is the word for the part that no friend added. */
export function whoAdded(line: CartLine, own: string): string {
  const friends = line.added_by ?? [];
  const rest = line.qty - friends.reduce((sum, f) => sum + f.qty, 0);
  const parts = friends.map((f) => `${f.name} × ${f.qty}`);
  if (rest > 0) parts.push(`${own} × ${rest}`);
  return `Added by: ${parts.join(", ")}`;
}

/** The token is after "#", so browsers do not send it when they load the page. */
export function shareUrl(origin: string, token: string): string {
  return `${origin}/group#${token}`;
}

export function tokenFromHash(hash: string): string | null {
  const token = hash.replace(/^#/, "");
  return /^[\w-]{20,100}$/.test(token) ? token : null;
}

/** The friend routes. They use the share token and never the login of this browser. */
export async function groupApi(token: string, body?: unknown): Promise<GroupView> {
  const response = await fetch(body ? "/api/group/items" : "/api/group", {
    method: body ? "POST" : "GET",
    headers: { "X-Group-Token": token, ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) throw readError(response.status, data);
  return data as GroupView;
}
