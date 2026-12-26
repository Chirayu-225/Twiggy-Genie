"""The user's delivery time limit: read from their words, never from the model."""

import pytest

from app.agent.timelimit import apply_time_limit, time_limit

SAMPLE = "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"


@pytest.mark.parametrize("message,minutes", [
    (SAMPLE, 30), ("in 45 min", 45), ("45mins max", 45), ("a 30-minute delivery", 30), ("within half an hour", 30),
    ("in half hour", 30), ("within an hour", 60), ("in 1 hour 30 minutes", 90), ("an hour and a half is fine", 90),
    ("1.5 hours", 90), ("quarter of an hour", 15), ("in thirty minutes", 30), ("forty five mins", 45),
    ("30 to 40 minutes", 40), ("not more than 30 minutes", 30), ("no more than 25 min", 25),
    ("30 minute mein chahiye", 30), ("30 min ke andar", 30), ("aadhe ghante mein khana chahiye", 30),
    ("adha ghanta", 30), ("ek ghante mein", 60), ("dedh ghante tak", 90), ("tees minute mein", 30),
    ("bees min me", 20), ("30 minute se zyada nahi", 30), ("आधे घंटे में", 30), ("३० मिनट में चाहिए", 30),
    ("तीस मिनट", 30), ("एक घंटे में", 60), ("not 30 minutes, 45 minutes", 45), ("no rush, but within 45 minutes", 45),
])
def test_a_limit_is_read(message, minutes):
    assert time_limit([message]) == (minutes, False)


@pytest.mark.parametrize("message", [
    "something under 300", "add 2 dosas", "make it 30", "under 30", "my budget is 500", "300 min order",
    "rating 4 min", "I ordered 30 minutes ago", "it has been 40 minutes", "40 minute ho gaye", "ek minute",
    "2 min ruko", "give me 10 minutes", "wait 10 minutes", "I will eat after 30 minutes", "30 minute baad",
    "2 minute noodles", "is it open 24 hours?", "why does it say 45 minutes", "45 minutes is too long",
    "clear my cart this time", "something fast",
])
def test_other_numbers_and_time_talk_are_not_a_limit(message):
    assert time_limit([message]) == (None, False)


@pytest.mark.parametrize("message", [
    "no time limit", "no rush", "there is no hurry", "any time is fine", "time doesn't matter",
    "remove the time limit", "cancel the 30 minute limit", "forget the time limit", "take your time",
    "it's ok if it takes longer", "koi jaldi nahi hai", "jaldi nahi", "time ki koi dikkat nahi",
    "late ho jaye to bhi chalega", "कोई जल्दी नहीं",
])
def test_the_user_can_cancel_the_limit(message):
    assert time_limit([SAMPLE, message]) == (None, True)


def test_the_latest_message_wins_and_others_keep_the_limit():
    assert time_limit([SAMPLE, "add the first one", "yes"]) == (30, False)
    assert time_limit([SAMPLE, "actually 45 minutes is fine"]) == (45, False)
    assert time_limit([SAMPLE, "no rush", "make it within 1 hour"]) == (60, False)


@pytest.mark.parametrize("tool", ["get_menu", "preview_order"])
def test_the_model_cannot_choose_the_limit_of_menu_and_preview(tool):
    assert apply_time_limit(tool, {"max_eta": 10}, {}, None, False) == ({}, {})
    assert apply_time_limit(tool, {"max_eta": 10}, {}, 30, False) == ({"max_eta": 30}, {})
    assert apply_time_limit(tool, {}, {"max_eta": 10}, 30, False) == ({"max_eta": 30}, {})
    assert apply_time_limit(tool, {}, {}, None, True) == ({}, {})


def test_search_gets_the_users_value_only_when_the_model_sent_one():
    assert apply_time_limit("search_restaurants", {}, {}, 30, False) == ({}, {})
    assert apply_time_limit("search_restaurants", {}, {"max_eta": 60}, 60, False) == ({"max_eta": 60}, {})
    assert apply_time_limit("search_restaurants", {"max_eta": 30}, {}, None, True) == ({}, {})
    assert apply_time_limit("search_restaurants", {"max_eta": 25}, {}, None, False) == ({"max_eta": 25}, {})
    assert apply_time_limit("add_to_cart", {"dish_id": "D0001"}, {}, 30, False) == ({"dish_id": "D0001"}, {})
