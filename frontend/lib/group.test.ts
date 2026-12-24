import { describe, expect, it } from "vitest";
import { shareUrl, tokenFromHash, whoAdded } from "./group";

const line = (qty: number, ...added_by: { name: string; qty: number }[]) => ({
  dish_id: "D0001",
  name: "Dosa",
  price: 10,
  qty,
  line_total: 10 * qty,
  added_by,
});

describe("group order helpers", () => {
  it("shows friends first and the rest as the host's", () => {
    expect(whoAdded(line(4, { name: "Asha", qty: 2 }, { name: "Ravi", qty: 1 }), "you")).toBe("Added by: Asha × 2, Ravi × 1, you × 1");
    expect(whoAdded(line(2, { name: "Asha", qty: 2 }), "you")).toBe("Added by: Asha × 2");
    expect(whoAdded(line(1), "the host")).toBe("Added by: the host × 1");
  });
  it("puts the token after the # and reads it back", () => {
    const token = "abcDEF_123-abcDEF_123-abcDEF_123";
    const url = shareUrl("https://x.test", token);
    expect(url).toBe(`https://x.test/group#${token}`);
    expect(tokenFromHash(new URL(url).hash)).toBe(token);
  });
  it("refuses a hash that is no token", () => {
    for (const bad of ["", "#", "#short", "#<script>alert(1)</script>aaaaaaaa", `#${"a".repeat(101)}`]) expect(tokenFromHash(bad)).toBeNull();
  });
});
