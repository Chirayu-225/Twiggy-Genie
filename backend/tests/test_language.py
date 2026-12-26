"""The reply language, read from the user's words. Table tests with the real dish names; no database, no LLM."""

import json
from pathlib import Path

import pytest

from app.agent.language import language_instruction, reply_language

DATA = Path(__file__).resolve().parents[2] / "data"
DISHES = sorted({d["name"] for d in json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))})
HINGLISH_CHAT, ENGLISH_CHAT, HINDI_CHAT = "mujhe biryani chahiye", "I want a biryani", "मुझे बिरयानी चाहिए"


@pytest.mark.parametrize("message", [
    "clear the cart", "add one paneer dish and jeera rice", "add paneer and jeera rice", "I want aloo paratha and dal makhani",
    "remove the raita", "make it two", "do you have masala dosa?", "chole bhature for me", "show me the main menu",
    "yes but remove the raita", "yes, place the order now", "no, keep the pani puri", "something nice", "a dessert under 150",
    "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian", "what is garam masala?", "I want a new order, chow mein please",
    "is the gulab jamun hot?", "order from Spice House 7, whatever they recommend", "get me a light jain lunch",
])
def test_english(message):
    assert reply_language([HINGLISH_CHAT, message], DISHES) == "English"


@pytest.mark.parametrize("message", [
    "cart khali karo", "paneer aur jeera rice add karo", "ek masala dosa", "do logon ke liye chicken biryani mangwa do",
    "teen sau ke andar kuch teekha khana chahiye, moongfali se allergy hai", "do kar do", "haan kar do", "biryani hata do",
    "jain khana chahiye, gluten bilkul nahi", "mujhe something spicy under 300 please", "Order kab aayega", "price kya hai?",
])
def test_hinglish(message):
    assert reply_language([ENGLISH_CHAT, message], DISHES) == "Hinglish"


@pytest.mark.parametrize("message", ["कार्ट खाली करो", "मुझे chicken biryani चाहिए", "हाँ कर दो भाई", "पनीर"])
def test_hindi(message):
    assert reply_language([ENGLISH_CHAT, message], DISHES) == "Hindi"


@pytest.mark.parametrize("message", [
    "yes", "Yes!", "no", "No.", "ok yes", "yes please", "no thanks", "haan", "nahi", "yes ₹343", "yes, I confirm the total",
    "हाँ", "नहीं", "2", "👍", "paneer tikka", "Veg Biryani", "jeera rice",
])
@pytest.mark.parametrize("earlier,language", [(HINGLISH_CHAT, "Hinglish"), (ENGLISH_CHAT, "English"), (HINDI_CHAT, "Hindi")])
def test_a_message_that_shows_no_language_keeps_the_earlier_one(message, earlier, language):
    assert reply_language([earlier, message], DISHES) == language
    assert reply_language([earlier, message, "yes"], DISHES) == language


def test_english_is_the_default():
    assert reply_language(["yes"], DISHES) == reply_language([], DISHES) == reply_language(["paneer tikka"], DISHES) == "English"


@pytest.mark.parametrize("dish", DISHES)
def test_no_dish_name_makes_an_english_message_hinglish(dish):
    assert reply_language([HINGLISH_CHAT, f"please add {dish} to the cart"], DISHES) == "English"


def test_the_instruction_names_the_language():
    assert "found by the app: English. Use no Hindi" in language_instruction("English")
    assert "Latin letters" in language_instruction("Hinglish") and "Devanagari" in language_instruction("Hindi")
