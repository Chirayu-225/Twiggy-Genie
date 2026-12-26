import { describe, expect, it } from "vitest";
import { traceNote } from "./trace";

const BUDGET = "Total ₹640 is above the budget of ₹500";

describe("tool trace notes", () => {
  it.each([
    ["EXTRA_CONFIRMATION_REQUIRED", `EXTRA_CONFIRMATION_REQUIRED: ${BUDGET}. Ask the user again.`, "Beyond your budget: waiting for your confirmation"],
    ["EXTRA_CONFIRMATION_REQUIRED", "EXTRA_CONFIRMATION_REQUIRED: Total ₹2400 is above ₹2000. Ask the user again.", "Order above Rs 2000: waiting for your confirmation"],
    ["LOOP_SECOND_CONFIRMATION_REQUIRED", "LOOP_SECOND_CONFIRMATION_REQUIRED: The total ₹640 is above the budget or ₹2000.", "Beyond your budget: waiting for your confirmation"],
    ["LOOP_SECOND_CONFIRMATION_REQUIRED", "LOOP_SECOND_CONFIRMATION_REQUIRED: The total ₹2001 is above the budget or ₹2000.", "Order above Rs 2000: waiting for your confirmation"],
    ["EXTRA_CONFIRMATION_REQUIRED", "", "Waiting for your second confirmation"],
    ["LOOP_NO_CLEAR_YES", "", "Waiting for a clear yes"],
    ["ALLERGEN_CONFLICT", "", "Not safe for your allergies"],
  ])("%s is an expected stop: %s", (code, summary, text) => {
    expect(traceNote(code, summary)).toEqual({ text, stop: true });
  });

  it.each([
    "ALLERGEN_CONFLICT", "CANCEL_NOT_ALLOWED", "CART_CHANGED", "CART_EMPTY", "CONFIRMATION_EXPIRED",
    "CONFIRMATION_NOT_FOUND", "CONFIRMATION_USED", "CONFIRMATION_VOIDED", "DIET_CONFLICT", "DIFFERENT_RESTAURANT",
    "DISH_NOT_FOUND", "EXTRA_CONFIRMATION_REQUIRED", "INVALID_ARGUMENTS", "INVALID_QTY", "ITEM_NOT_IN_CART",
    "LOOP_ALREADY_REFUSED", "LOOP_CONFIRM_IN_NEW_TURN", "LOOP_NO_CLEAR_YES", "LOOP_REMOVAL_NOT_CLEAR",
    "LOOP_SECOND_CONFIRMATION_REQUIRED", "LOOP_STEP_LIMIT", "LOOP_SUBSTITUTE_NOT_AGREED", "LOOP_UNKNOWN_CONFIRMATION", "LOOP_WAITING_FOR_ANSWER",
    "ORDER_NOT_FOUND", "OUT_FOR_DELIVERY", "QTY_LIMIT", "RESTAURANT_CLOSED", "RESTAURANT_NOT_FOUND", "TOOL_ERROR",
    "UNKNOWN_CITY", "STOPPED", "HTTP_500", "SOMETHING_NEW",
  ])("never shows the code or the error text of %s", (code) => {
    const { text } = traceNote(code, `${code}: secret server text`);
    expect(text).not.toMatch(/[A-Z]{2,}_|secret/);
    expect(text.length).toBeLessThanOrEqual(55);
  });

  it.each(["SOMETHING_NEW", "TOOL_ERROR", "toString", null, undefined])("uses the generic note for %s", (code) => {
    expect(traceNote(code, "x")).toEqual({ text: "This step was not done", stop: false });
  });
});
