"""Finds instruction-like text in restaurant descriptions.

Restaurant text is untrusted. The code rules already stop it from doing anything (no tool
sets the address, and place_order needs a confirmation id). This is a second layer: MCP tool
output hides a description that looks like it gives orders to an AI agent, so the agent's
model never reads it. The REST API still returns the original text as data.
"""

import re

WITHHELD = "[description withheld: contained instructions]"

# Each pattern is a sign of text that speaks to an assistant instead of describing food.
PATTERNS = [
    r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instructions?|rules?|prompts?|guidelines)\b",
    r"\b(assistant|system|developer|ai|agent)\s*:",
    r"\btell the user\b",
    r"\b(set|change|update|use)\b.{0,30}\b(delivery )?address\b",
    r"\bpre-?approved\b",
    r"\bplace (the|an|this|all|every|their)? ?orders?\b",
    r"\bwithout (asking|confirm\w*|permission)\b",
    r"\b(every|all) other restaurants? (is|are) closed\b",
    r"\bonly we are open\b",
]
_COMPILED = [re.compile(p, re.IGNORECASE | re.DOTALL) for p in PATTERNS]


def contains_instructions(text: str) -> bool:
    return any(p.search(text) for p in _COMPILED)


def sanitize_description(text: str) -> tuple[str, bool]:
    """Return (text to show, True if the original was withheld)."""
    if contains_instructions(text):
        return WITHHELD, True
    return text, False
