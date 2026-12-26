"""removable: which cart dishes a message clearly asks to remove. Table tests, no database and no LLM."""

import json
import time
from pathlib import Path

import pytest

from app.agent import removals
from app.agent.checks import base_name
from app.agent.removals import removable

ONE = ["Veg Dum Biryani"]
FOUR = ["Veg Dum Biryani (Large)", "Masala Dosa", "Mysore Masala Dosa", "Kadai Paneer (Combo)"]
MENU = sorted({base_name(d["name"]) for d in
               json.loads((Path(__file__).resolve().parents[2] / "data/dishes.json").read_text(encoding="utf-8"))})


@pytest.mark.parametrize("message", [
    "remove it", "Remove it please", "ok remove it", "yes, remove it", "remove", "delete the item", "cancel it", "take it out",
    "remove everything", "remove all", "clear the cart", "empty my cart", "clear it", "start over",
    "remove the Veg Dum Biryani", "remove the biryani", "remove biriyani", "remove veg biryani", "drop the biryani",
    "remove the biryani from my cart", "can you remove the biryani please?", "I want to remove the biryani", "take the biryani out",
    "I don't want the biryani", "don't want it anymore", "remove the raita and the biryani", "remove the biryani and add a dosa",
    "remove 1 biryani", "no, remove the biryani", "swap the biryani for something mild", "replace the biryani with a dosa",
    "change it to dosa", "give me a dosa instead of the biryani",
    # Hinglish
    "hata do", "isko hata do", "biryani hata do", "veg biryani hatao", "biryani ko hata do", "biryani nikal do", "biryani nahi chahiye",
    "sab hata do", "sab kuch hata do", "cart khali karo", "cart se biryani hata do", "haan par biryani hata do", "biryani wala hata do",
    "biryani cancel kar do", "biryani ki jagah dosa", "biryani ko dosa se badal do",
    "biryani hta do", "biryani hatwa do", "biryani hatado yaar", "biryani ko cart se nikal do", "biryani nhi chahiye",
    "mujhe biryani nahi chahiye", "biryani mat bhejna", "biryani hata sakte ho kya?", "biryani cancel karo", "poora cart saaf kar do",
    "biryani ke badle dal makhani", "biryani hata ke idli daal do", "biryani badal ke kuch kam spicy do", "haan lekin biryani hata do",
    # Hindi
    "बिरयानी मत भेजो", "कार्ट साफ कर दो", "बिरयानी की जगह डोसा", "इसे हटा दो", "हटा दो", "बिरयानी हटा दो", "वेज दम बिरयानी हटाओ", "बिरयानी नहीं चाहिए", "सब हटा दो", "कार्ट खाली करो",
    "कार्ट से बिरयानी हटा दीजिए", "हाँ, लेकिन बिरयानी हटा दो",
])
def test_a_clear_request_for_the_only_dish(message):
    assert removable(message, ONE) == {0}


@pytest.mark.parametrize("message", [
    # something that is not in the cart
    "yes but remove the raita", "remove the raita", "remove raita and coke", "yes without onion", "I don't want the raita",
    "remove the chicken biryani", "remove the dosa", "remove the raita from the biryani", "yes, remove the raita, remove it",
    "the raita, remove it", "swap the raita for a coke", "add a dosa and remove the raita", "remove the extra charges",
    "raita hata do", "haan par raita hata do", "raita nahi chahiye", "biryani se raita hata do", "raita ki jagah coke",
    "रायता हटा दो", "हाँ, लेकिन रायता हटा दो", "रायता नहीं चाहिए",
    "haan lekin raita nikal do", "raita nhi chahiye", "raita mat dalna", "raita ke badle coke", "raita hata ke coke daal do",
    # no request to remove
    "ek aur", "haan ek aur kar do", "do aur bhejo", "biryani theek hai", "nahi", "haan", "biryani kam karo", "kam teekha kar do",
    "yes", "no", "ok", "biryani", "make it two", "add one more biryani", "what is in my cart?", "is the biryani spicy?",
    "order a dosa", "change the address", "change the quantity", "how do I remove a dish?", "make it one", "reduce the biryani",
    # the opposite, or not sure
    "biryani mat hatana", "nahi biryani mat hatao", "biryani rehne do", "biryani rakho", "biryani hata du kya?", "biryani ya dosa hata do",
    "बिरयानी रहने दो", "बिरयानी हटा दूँ क्या?",
    "don't remove the biryani", "do not remove it", "keep the biryani", "biryani mat hatao", "बिरयानी मत हटाओ", "should I remove it?",
    "what if I remove the biryani?", "remove the biryani or the dosa", "cancel my order", "remove everything except the biryani", "",
])
def test_not_clear_so_nothing_goes(message):
    assert removable(message, ONE) == set()


@pytest.mark.parametrize("message, expected", [
    ("remove it", set()), ("remove the dosa", set()), ("remove both", set()), ("dosa hata do", set()),  # which one?
    ("remove the masala dosa", {1}), ("remove the mysore dosa", {2}), ("remove all the dosas", {1, 2}),
    ("remove the paneer", {3}), ("पनीर हटा दो", {3}), ("remove the large biryani", {0}), ("remove the paneer combo", {3}),
    ("remove the paneer and the biryani", {0, 3}), ("paneer aur biryani hata do", {0, 3}), ("remove paneer, not biryani", {3}),
    ("remove the paneer, keep the biryani", {3}), ("remove the paneer, the raita and the biryani", {0, 3}),
    ("clear the cart", {0, 1, 2, 3}), ("remove everything", {0, 1, 2, 3}), ("remove everything but keep the paneer", {0, 1, 2}),
    ("remove everything except the paneer", {0, 1, 2}), ("sab hata do paneer chhod ke", {0, 1, 2}), ("keep only the paneer", {0, 1, 2}),
    ("remove everything except the raita", set()), ("remove the dosas except the masala dosa", set()),
    ("swap the paneer for something less spicy", {3}), ("instead of the paneer give me idli", {3}),
    ("biryani theek hai, paneer hata do", {3}), ("the biryani is good, remove the paneer", {3}), ("dono dosa hata do", {1, 2}),
    ("saare dosa hata do", {1, 2}), ("biryani aur paneer dono hata do", {0, 3}), ("sirf paneer rakho", {0, 1, 2}),
    ("paneer rehne do, biryani hata do", {0}), ("wo wala hata do", set()), ("biryani ya paneer hata do", set()),
    ("biryani rakho paneer hatao", set()), ("paneer ki jagah idli de do", {3}),
    ("remove paneer add idli", set()),  # two commands with nothing between them
])
def test_more_dishes_in_the_cart(message, expected):
    assert removable(message, FOUR) == expected


@pytest.mark.parametrize("last_reply, message, expected", [
    ("Do you want me to remove the Kadai Paneer?", "yes", {3}),
    ("Kya main Kadai Paneer hata doon?", "haan", {3}),
    ("क्या मैं कढ़ाई पनीर हटा दूँ?", "हाँ", {3}),
    ("Your cart has food from another restaurant. Should I clear the cart?", "yes", {0, 1, 2, 3}),
    ("Should I swap the Kadai Paneer for Idli Sambar?", "yes", {3}),
    ("Should I remove the Kadai Paneer or place the order?", "yes", set()),  # yes to what?
    ("There is no raita to remove. Shall I place the order?", "yes", set()),
    ("I can remove the Kadai Paneer. Shall I place the order?", "yes", set()),
    ("Do you want me to remove the Kadai Paneer?", "no", set()),
    ("Do you want me to remove the Kadai Paneer?", "ok", set()),
    ("Which one should I remove: Masala Dosa or Mysore Masala Dosa?", "the mysore one", {2}),
    ("Which dish should I remove?", "paneer", {3}), ("Which dish should I remove?", "raita", set()),
    ("I added Kadai Paneer (Combo) for ₹300.", "remove it", {3}),  # "it" is the dish in the last reply
    ("I added Kadai Paneer (Combo) and Masala Dosa.", "remove it", set()),
])
def test_the_last_reply_gives_the_meaning(last_reply, message, expected):
    assert removable(message, FOUR, last_reply=last_reply) == expected


@pytest.mark.parametrize("message, expected", [
    ("the dal", {3}), ("yes", {3}), ("no, leave it", set()), ("keep the paneer", set()), ("remove the biryani", {0}),
])
def test_a_swap_can_finish_one_message_later(message, expected):
    assert removable(message, FOUR, last_reply="Dal Makhani is milder. Shall I add it?",
                     previous="swap the paneer for something less spicy") == expected


@pytest.mark.parametrize("message, cart, expected", [
    ("make it one", ONE, {0}), ("only one biryani", ONE, {0}), ("reduce the biryani", ONE, {0}), ("change it to 1", ONE, {0}),
    ("biryani ek kar do", ONE, {0}), ("biryani kam karo", ONE, {0}), ("make it two", ONE, {0}), ("remove one biryani", ONE, {0}),
    ("बिरयानी एक कर दो", ONE, {0}), ("make the paneer 1", FOUR, {3}), ("paneer do kar do", FOUR, {3}),
    ("ek kar do", ONE, {0}), ("do kar do", ONE, {0}), ("biryani 2 kr do", FOUR, {0}), ("biryani sirf ek", FOUR, {0}), ("ek plate kam", ONE, {0}),
    ("ek kam kar do", ONE, {0}), ("biryani thodi kam karo", ONE, {0}), ("biryani ki quantity ek karo", FOUR, {0}),
    ("ek aur", ONE, set()), ("haan ek aur kar do", ONE, set()), ("aur ek", ONE, set()), ("ek aur biryani", ONE, set()), ("एक और", ONE, set()),
    ("one more please", ONE, set()), ("ek biryani badha do", ONE, set()), ("raita ek kar do", ONE, set()), ("kam teekha kar do", ONE, set()),
    ("make the raita one", ONE, set()), ("reduce the raita", ONE, set()), ("less spicy please", ONE, set()), ("make it one", FOUR, set()),
    ("add one more biryani", ONE, set()), ("yes", ONE, set()), ("don't reduce it", ONE, set()),
])
def test_a_lower_quantity(message, cart, expected):
    assert removable(message, cart, reduce=True) == expected


def test_a_yes_to_a_question_about_the_quantity():
    asked = "Do you want to reduce Kadai Paneer to 1?"
    assert removable("yes", FOUR, last_reply=asked, reduce=True) == {3} and removable("yes", FOUR, last_reply=asked) == set()
    assert removable("yes", FOUR, last_reply="Place the order for 2 Kadai Paneer?", reduce=True) == set()


@pytest.mark.parametrize("dish", MENU)
def test_every_dish_of_the_menus_can_be_named(dish):
    """No dish word may be a command or a filler word, or a removal of that dish would be read wrongly."""
    for message in (f"remove the {dish}", f"{dish} hata do", f"I don't want the {dish}", f"yes but remove {dish}"):
        assert removable(message, [dish, "Test Item"]) == {0}, message
        assert removable(message, ["Test Item"]) == set(), message
    for word in dish.split():
        assert removable(f"remove the {word}", [dish, "Test Item"]) == {0}, word


def test_words_of_the_menus_are_not_taken_for_typos_of_each_other():
    known = {w for dish in MENU for w in removals._name_words(dish)}
    assert not known & removals._FILLERS
    for word in known:
        assert removals._matches({word}, list(known - {word})) == set(), word


@pytest.mark.parametrize("words", [15, 1000])
def test_a_long_message_is_not_clear_and_does_not_hang(words):
    text = "remove the biryani ko " * words
    started = time.monotonic()
    assert words == 15 or removable(text, ONE) == set()
    removable(text, ONE, last_reply=text + "?", previous=text)
    assert time.monotonic() - started < 1


@pytest.mark.parametrize("message", [
    "swap out the paneer", "can you swap out the paneer?", "switch out the paneer", "swap the paneer out",
    "swap out the paneer for something milder", "switch out the paneer with a dal", "please switch the paneer out",
    "swap out the paneer for dal makhani",
])
def test_swap_out_and_switch_out_allow_the_named_dish(message):
    assert removable(message, ["Paneer Tikka", "Dal Makhani"]) == {0}


@pytest.mark.parametrize("message", [
    "don't swap out the paneer", "do not switch out the paneer", "dont swap the paneer out",
    "never switch the paneer out", "swap out", "swap out the naan",
])
def test_swap_out_with_a_no_or_an_unknown_dish_allows_nothing(message):
    assert removable(message, ["Paneer Tikka", "Dal Makhani"]) == set()
