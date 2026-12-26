"""Fixed texts of Genie: what it says when a tool refused and the model then said nothing, and the question
before a cart of another restaurant is cleared (switch_question).

The server's code and message are written for programs and for the model, so the user gets a fixed
sentence for each code instead. No such sentence names a dish or asks a question: this reply is saved as
Genie's last one, and removals.py reads dish names and questions there.
"""

from typing import Any

from app.agent.language import HINDI, HINGLISH
from app.guardrails import EXTRA_CONFIRMATION_THRESHOLD

UNKNOWN = "I could not complete that step."
NEW_PREVIEW = "A new order preview is needed."
ONE_RESTAURANT = "One order can use only one restaurant."

SENTENCES = {
    "ALLERGEN_CONFLICT": "That is not safe for your allergies.",
    "DIET_CONFLICT": "That does not fit your diet.",
    "RESTAURANT_CLOSED": "That restaurant is closed now.",
    "DIFFERENT_RESTAURANT": ONE_RESTAURANT,
    "INVALID_QTY": "That quantity is not possible.",
    "QTY_LIMIT": "The quantity limit was reached.",
    "CART_EMPTY": "Your cart is empty.",
    "CART_CHANGED": NEW_PREVIEW,
    "CONFIRMATION_NOT_FOUND": NEW_PREVIEW,
    "CONFIRMATION_USED": NEW_PREVIEW,
    "CONFIRMATION_VOIDED": NEW_PREVIEW,
    "CONFIRMATION_EXPIRED": NEW_PREVIEW,
    "ITEM_NOT_IN_CART": "That dish is not in your cart.",
    "DISH_NOT_FOUND": "I could not find that dish.",
    "RESTAURANT_NOT_FOUND": "I could not find that restaurant.",
    "ORDER_NOT_FOUND": "I could not find that order.",
    "UNKNOWN_CITY": "There are no restaurants in that city.",
    "OUT_FOR_DELIVERY": "The order is already out for delivery.",
    "CANCEL_NOT_ALLOWED": "That order cannot be cancelled now.",
    "UNAUTHORIZED": "Please log in again.",
}


def _sentence(error: dict[str, Any]) -> str:
    code = error.get("code")
    if code == "EXTRA_CONFIRMATION_REQUIRED":
        total = error.get("total")
        if not isinstance(total, int):
            return "I need your second confirmation before I place the order."
        limit = f"above Rs {EXTRA_CONFIRMATION_THRESHOLD}" if total > EXTRA_CONFIRMATION_THRESHOLD else "beyond your budget"
        return f"The order is {limit}, so I need your confirmation."
    return SENTENCES.get(code, UNKNOWN) if isinstance(code, str) else UNKNOWN


def refusal_reply(errors: list[dict[str, Any]]) -> str:
    """One sentence for each kind of refusal, in the order of the refusals."""
    return " ".join(dict.fromkeys(map(_sentence, errors)))


def switch_question(language: str, cart: dict[str, Any], new_dishes: list[str]) -> str:
    """Asks to clear the cart, because the new dishes are from another restaurant."""
    held = ", ".join(f"{item['qty']} x {item['name']}" for item in cart["items"])
    place, new = cart["restaurant_name"], ", ".join(new_dishes)
    if language == HINDI:
        return (f"आपके कार्ट में {place} से यह है: {held}। एक ऑर्डर में एक ही रेस्टोरेंट हो सकता है। "
                f"क्या मैं कार्ट खाली करके {new} जोड़ दूँ?")
    if language == HINGLISH:
        return (f"Aapke cart mein {place} se yeh hai: {held}. Ek order mein ek hi restaurant ho sakta hai. "
                f"Kya main cart khali karke {new} add kar doon?")
    return f"Your cart has {held} from {place}. {ONE_RESTAURANT} Do you want me to clear the cart and add {new}?"
