"""Checks on what the model does, as pure functions: no database and no HTTP.

Only facts that code can decide are checked here. Rules about meaning (is this an offer to relax an
allergy? is this name invented?) are in the system prompt, because a text match would often be wrong.
"""

import re
from collections.abc import Iterable
from typing import Any

# ---------- limits that nobody gave ----------

LIMIT_TOOLS = {"search_restaurants", "get_menu"}
# A limit with no number in the user's words is still theirs if they asked for the quality itself.
CUES = {
    "max_eta": re.compile(r"\b(fast|quick|quickly|soon|asap|hurry|urgent|jaldi)\b", re.I),
    "min_rating": re.compile(r"\b(rating|ratings|rated|stars?|best|top|good|accha|achha)\b|★", re.I),
    "max_price_band": re.compile(r"\b(cheap|cheaper|cheapest|affordable|inexpensive|budget|low[- ]cost|sasta|saste|sasti)\b", re.I),
    "max_spice": re.compile(r"\b(spicy|spice|spices|mild|hot|teekha|tikha|mirch|mirchi)\b", re.I),
}
NO_EFFECT = {"min_rating": lambda v: v <= 0, "max_price_band": lambda v: v >= 4, "max_spice": lambda v: v >= 5}
NUMBERED = {"max_price", "max_eta"}  # an exact number in the user's words is enough


def numbers(text: str) -> set[int]:
    return {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text)}


def drop_unstated_limits(tool: str, args: dict[str, Any], user_texts: Iterable[str],
                         budget: int | None) -> tuple[dict[str, Any], dict[str, Any]]:
    """(arguments to use, limits removed). A limit stays if the user or the profile gave it."""
    if tool not in LIMIT_TOOLS:
        return args, {}
    said = "\n".join(user_texts)
    given = numbers(said)
    removed = {}
    for name in ("max_price", "max_eta", "min_rating", "max_price_band", "max_spice"):
        value = args.get(name)
        if value is None or isinstance(value, bool) or not isinstance(value, int | float):
            continue  # a wrong type goes to the tool, which answers with its own error
        stated = (
            (name in NO_EFFECT and NO_EFFECT[name](value))
            or (name in NUMBERED and value in given)
            or (name == "max_price" and value == budget)
            or (name in CUES and CUES[name].search(said) is not None)
        )
        if not stated:
            removed[name] = value
    return {k: v for k, v in args.items() if k not in removed}, removed
