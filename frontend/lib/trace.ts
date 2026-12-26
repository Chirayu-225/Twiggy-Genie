/**
 * The one mapping from an error code to words for the user, for the tool trace and every other error
 * in the UI. No screen shows an error code or the error text: the server writes both for programs and
 * for the model. A "stop" is a safety or order rule that did its job.
 */

export type TraceNote = { text: string; stop: boolean };

const stop = (text: string): TraceNote => ({ text, stop: true });
const problem = (text: string): TraceNote => ({ text, stop: false });

const UNKNOWN = problem("This step was not done");

const NOTES: Record<string, TraceNote> = {
  // waiting for the user
  LOOP_NO_CLEAR_YES: stop("Waiting for a clear yes"),
  LOOP_CONFIRM_IN_NEW_TURN: stop("Waiting for a clear yes"),
  LOOP_UNKNOWN_CONFIRMATION: stop("Waiting for an order preview"),
  LOOP_REMOVAL_NOT_CLEAR: stop("Waiting for you to say what to remove"),
  LOOP_SUBSTITUTE_NOT_AGREED: stop("Waiting for you to agree to a different dish"),
  LOOP_WAITING_FOR_ANSWER: stop("Waiting for your answer"),
  CONFIRMATION_NOT_FOUND: stop("A new order preview is needed"),
  CONFIRMATION_EXPIRED: stop("The preview expired: a new one is needed"),
  CONFIRMATION_USED: stop("This preview was already used"),
  CONFIRMATION_VOIDED: stop("The cart changed: a new preview is needed"),
  CART_CHANGED: stop("The cart changed: a new preview is needed"),
  // safety and order rules
  ALLERGEN_CONFLICT: stop("Not safe for your allergies"),
  FRIEND_ALLERGEN: stop("Not safe for your allergies"),
  DIET_CONFLICT: stop("Does not fit your diet"),
  NOT_ALLOWED_FOR_HOST: stop("Not allowed for this order"),
  RESTAURANT_CLOSED: stop("The restaurant is closed"),
  DIFFERENT_RESTAURANT: stop("One order can use only one restaurant"),
  WRONG_RESTAURANT: stop("One order can use only one restaurant"),
  QTY_LIMIT: stop("The quantity limit was reached"),
  OUT_FOR_DELIVERY: stop("The order is already out for delivery"),
  CANCEL_NOT_ALLOWED: stop("This order cannot be cancelled now"),
  LOOP_ALREADY_REFUSED: stop("This step was already refused"),
  LOOP_STEP_LIMIT: stop("Step limit reached for this message"),
  // ordinary problems
  CART_EMPTY: problem("The cart is empty"),
  ITEM_NOT_IN_CART: problem("That dish is not in the cart"),
  DISH_NOT_FOUND: problem("That dish was not found"),
  RESTAURANT_NOT_FOUND: problem("That restaurant was not found"),
  ORDER_NOT_FOUND: problem("That order was not found"),
  UNKNOWN_CITY: problem("No restaurants in that city"),
  STOPPED: problem("Stopped"),
  // group orders
  GROUP_LINK_INVALID: problem("This link is not valid any more. Ask your friend for a new one."),
  GROUP_RATE_LIMIT: stop("Too many requests with this link. Wait a minute."),
  GROUP_ITEM_LIMIT: stop("The limit of dishes for this link was reached"),
  GROUP_CART_EMPTY: problem("The cart is empty now. Your friend must add the first dish."),
  INVALID_NAME: problem("Use a short name: letters, digits or spaces"),
  INVALID_QTY: problem("That quantity is not possible"),
  // chat
  LLM_UNAVAILABLE: problem("The AI models are busy. Try again in a minute."),
  CONVERSATION_BUSY: problem("This chat is still answering your last message. Wait for it to finish."),
  CONVERSATION_NOT_FOUND: problem("That chat was not found"),
  AGENT_ERROR: problem("Something went wrong. Please try again."),
  NETWORK: problem("Could not reach the server. Check your connection and try again."),
  UNAUTHORIZED: problem("Please log in again."),
};

/** Both codes cover two limits, so the total in the text says which one to name. */
const SECOND_YES = new Set(["EXTRA_CONFIRMATION_REQUIRED", "LOOP_SECOND_CONFIRMATION_REQUIRED"]);
const EXTRA_THRESHOLD = 2000;

/** The note for a known code, or null. `text` is the server's text: read for the total, never shown. */
export function knownNote(code: string | null | undefined, text = ""): TraceNote | null {
  if (code && SECOND_YES.has(code)) {
    const total = /total ₹(\d+)/i.exec(text);
    if (!total) return stop("Waiting for your second confirmation");
    return stop(
      Number(total[1]) > EXTRA_THRESHOLD
        ? "Order above Rs 2000: waiting for your confirmation"
        : "Beyond your budget: waiting for your confirmation",
    );
  }
  return code && Object.hasOwn(NOTES, code) ? NOTES[code] : null;
}

export function traceNote(code: string | null | undefined, summary = ""): TraceNote {
  return knownNote(code, summary) ?? UNKNOWN;
}
