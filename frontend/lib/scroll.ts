/** The chat scroll rule. Pure functions, so the rule is tested without a browser. */

/** Farther than this from the bottom means the user scrolled up on purpose. */
export const NEAR_BOTTOM_PX = 80;

export interface ScrollBox {
  scrollHeight: number;
  scrollTop: number;
  clientHeight: number;
}

/** Pixels of content below the visible part. 0 means the view is at the bottom. */
export function distanceFromBottom(box: ScrollBox): number {
  return Math.max(0, box.scrollHeight - box.scrollTop - box.clientHeight);
}

export type ScrollDecision = "scroll" | "show_new_messages";

/**
 * What to do when content is added. `distance` is measured before the content grew
 * (from the last scroll event), because growth itself would make the gap look large.
 * Within 80 px of the bottom: follow the new content. Farther: leave the view alone
 * and offer a "New messages" button.
 */
export function decideScroll(distance: number): ScrollDecision {
  return distance > NEAR_BOTTOM_PX ? "show_new_messages" : "scroll";
}
