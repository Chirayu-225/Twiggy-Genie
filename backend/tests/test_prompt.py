"""The Genie system prompt. These tests check what the prompt says and its size. They cannot show that
a real model follows it: only a live eval run can (scripts/eval.py)."""

import re

from app.agent.prompt import build_system_prompt

LONGEST = build_system_prompt(
    diet="eggetarian", city="Bengaluru", budget=100000,
    allergens=["dairy", "egg", "fish", "gluten", "peanut", "sesame", "shellfish", "soy", "tree_nut"])


def line(prompt, start):
    return next(text for text in prompt.splitlines() if text.startswith(start))


def test_prompt_is_under_450_words_with_every_allergen():
    assert len(LONGEST.split()) < 450


def test_profile_values_are_filled_in():
    prompt = build_system_prompt(diet="jain", allergens=[], city="Pune", budget=450)
    assert "Diet: jain" in prompt and "Allergens: none" in prompt and "City: Pune" in prompt and "₹450" in prompt
    assert not re.search(r"\{(diet|allergens|city|budget)\}", prompt)


def test_a_request_with_no_clear_need_gets_one_question_before_any_cart_change():
    rule = line(LONGEST, "- If a food request names no dish")
    assert '"something nice"' in rule and "ask exactly ONE short question and stop" in rule
    assert "Do not change the cart before the user answers" in rule


def test_a_clear_request_gets_action_and_no_question():
    assert "act without a question" in line(LONGEST, "- Otherwise the request is clear")


def test_reply_language_follows_the_latest_message():
    rule = line(LONGEST, "Keep replies short")
    assert "Reply in the language of the user's latest message" in rule
    assert "English gets English" in rule and "gets Hinglish" in rule
    assert "Kannada" not in LONGEST  # no list of example languages that a model may copy


def test_rules_that_code_cannot_check_reliably_are_in_the_prompt():
    assert "a tool returned in this chat" in line(LONGEST, "- Name only dishes") and "Search before" in LONGEST
    assert "relax a diet or allergy" in line(LONGEST, "- Never offer")
    rule = line(LONGEST, "- Named dish unavailable or unsafe")
    assert "ask before adding another" in rule and "leave no new cart item" in rule
