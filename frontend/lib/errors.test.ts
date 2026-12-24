import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { ApiError, readError } from "./api";
import { friendlyError } from "./chatState";
import { errorText, loginErrorText } from "./errors";

const RAW = "Dish D0001 is not allowed for this user: SECRET server text";
const api = (status: number, code: string, message = RAW) => new ApiError(status, code, message);

describe("error texts", () => {
  it.each([
    ["ALLERGEN_CONFLICT", "Not safe for your allergies"],
    ["DIFFERENT_RESTAURANT", "One order can use only one restaurant"],
    ["CART_EMPTY", "The cart is empty"],
    ["FRIEND_ALLERGEN", "Not safe for your allergies"],
    ["GROUP_LINK_INVALID", "This link is not valid any more. Ask your friend for a new one."],
  ])("maps %s", (code, text) => {
    expect(errorText(api(422, code), "Fallback.")).toBe(text);
  });

  it("uses the total to name the limit", () => {
    const body = { detail: { code: "EXTRA_CONFIRMATION_REQUIRED", message: "Total ₹2400 is above ₹2000." } };
    expect(errorText(readError(409, body), "x")).toBe("Order above Rs 2000: waiting for your confirmation");
  });

  it.each([
    api(500, "HTTP_500"),
    api(418, "SOMETHING_NEW"),
    readError(422, { detail: [{ msg: RAW, loc: ["body"] }] }),
    readError(422, { detail: RAW }),
    readError(502, null),
  ])("shows the fallback, never the code or text of %o", (error) => {
    expect(errorText(error, "Could not do it.")).toBe("Could not do it.");
  });

  it("handles login, too many requests and no network", () => {
    expect(errorText(api(401, "HTTP_401"), "x")).toBe("Please log in again.");
    expect(errorText(api(429, "HTTP_429"), "x")).toBe("Too many requests. Wait a minute.");
    expect(errorText(new TypeError("Failed to fetch"), "x")).toBe("Could not reach the server. Try again.");
  });

  it.each(["login", "signup"] as const)("never shows server text on the %s form", (mode) => {
    for (const status of [401, 409, 422, 500]) {
      expect(loginErrorText(api(status, `HTTP_${status}`), mode)).not.toMatch(/SECRET|HTTP_/);
    }
  });

  it("gives the chat a general text for an unknown code", () => {
    expect(friendlyError("HTTP_500")).toBe("Something went wrong. Please try again.");
    expect(friendlyError("LLM_UNAVAILABLE")).toContain("busy");
  });

  it("no screen reads the server's error text", () => {
    for (const folder of ["../app", "../components"]) {
      const root = fileURLToPath(new URL(folder, import.meta.url));
      for (const file of readdirSync(root, { recursive: true, encoding: "utf8" }).filter((f) => f.endsWith(".tsx"))) {
        expect(readFileSync(`${root}/${file}`, "utf8"), file).not.toMatch(/\.message\b|\$\{[^}]*\.code\b|\{[\w.]*\.code\}/);
      }
    }
  });
});
