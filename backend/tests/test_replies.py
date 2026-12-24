"""The reply after a refusal: a fixed sentence for each code, never the server's code or text."""

import re
from pathlib import Path

import pytest

from app.agent.removals import removable
from app.agent.replies import SENTENCES, UNKNOWN, refusal_reply

APP = Path(__file__).resolve().parents[1] / "app"
RAW = "SECRET server text about D0001"
# Group order codes never come from a tool: only the friend routes raise them.
FRIEND_ONLY = {"GROUP_LINK_INVALID", "GROUP_RATE_LIMIT", "GROUP_CART_EMPTY", "GROUP_ITEM_LIMIT", "INVALID_NAME",
               "WRONG_RESTAURANT", "FRIEND_ALLERGEN", "NOT_ALLOWED_FOR_HOST"}
CHAT_ONLY = {"CONVERSATION_BUSY", "CONVERSATION_NOT_FOUND"}  # the chat route, not a tool


def server_codes() -> set[str]:
    source = "\n".join(path.read_text(encoding="utf-8") for path in APP.rglob("*.py"))
    found = re.findall(r'(?:CommerceError\(\s*\d+,|Problem\()\s*"([A-Z_]+)"', source)
    return set(found) - FRIEND_ONLY - CHAT_ONLY


def test_every_tool_code_has_its_own_sentence():
    codes = server_codes() - {"EXTRA_CONFIRMATION_REQUIRED"}
    assert len(codes) > 15 and codes - set(SENTENCES) == set()


@pytest.mark.parametrize("code", sorted(SENTENCES) + [
    "EXTRA_CONFIRMATION_REQUIRED", "TOOL_ERROR", "INVALID_ARGUMENTS", "SOMETHING_NEW", None, 7,
])
def test_no_code_and_no_server_text(code):
    said = refusal_reply([{"code": code, "message": RAW}])
    assert said and "SECRET" not in said and not re.search(r"[A-Z]{2,}_|D0001|\?", said)


@pytest.mark.parametrize("error", [{"code": "SOMETHING_NEW"}, {"code": "TOOL_ERROR"}, {}])
def test_unknown_codes_get_the_generic_sentence(error):
    assert refusal_reply([error]) == UNKNOWN


@pytest.mark.parametrize("total, words", [(640, "beyond your budget"), (2000, "beyond your budget"),
                                          (2001, "above Rs 2000"), (None, "second confirmation")])
def test_the_second_confirmation_names_the_limit(total, words):
    error = {"code": "EXTRA_CONFIRMATION_REQUIRED", "message": RAW} | ({"total": total} if total else {})
    assert words in refusal_reply([error])


def test_each_sentence_appears_once_in_order():
    errors = [{"code": code} for code in ("CART_CHANGED", "CONFIRMATION_USED", "ALLERGEN_CONFLICT", "CART_CHANGED")]
    assert refusal_reply(errors) == f"{SENTENCES['CART_CHANGED']} {SENTENCES['ALLERGEN_CONFLICT']}"


def test_the_reply_cannot_make_a_yes_remove_a_dish():
    cart = ["Veg Biryani", "Raita"]
    for code in SENTENCES:
        assert removable("yes", cart, last_reply=refusal_reply([{"code": code}])) == set()
