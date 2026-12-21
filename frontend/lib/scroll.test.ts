import { describe, expect, it } from "vitest";
import { decideScroll, distanceFromBottom, NEAR_BOTTOM_PX } from "./scroll";

describe("distanceFromBottom", () => {
  it("is 0 at the bottom and counts the hidden pixels below", () => {
    expect(distanceFromBottom({ scrollHeight: 1000, scrollTop: 600, clientHeight: 400 })).toBe(0);
    expect(distanceFromBottom({ scrollHeight: 1000, scrollTop: 500, clientHeight: 400 })).toBe(100);
  });
  it("never goes below 0 (overscroll, fractional values)", () => {
    expect(distanceFromBottom({ scrollHeight: 1000, scrollTop: 601, clientHeight: 400 })).toBe(0);
  });
  it("is 0 when the content is shorter than the box", () => {
    expect(distanceFromBottom({ scrollHeight: 200, scrollTop: 0, clientHeight: 400 })).toBe(0);
  });
});

describe("decideScroll", () => {
  it("follows new content when the view is at the bottom", () => {
    expect(decideScroll(0)).toBe("scroll");
  });
  it("follows new content up to exactly 80 px from the bottom", () => {
    expect(NEAR_BOTTOM_PX).toBe(80);
    expect(decideScroll(79)).toBe("scroll");
    expect(decideScroll(80)).toBe("scroll");
  });
  it("leaves the view alone and shows the button when the user is more than 80 px up", () => {
    expect(decideScroll(81)).toBe("show_new_messages");
    expect(decideScroll(1500)).toBe("show_new_messages");
  });
});
