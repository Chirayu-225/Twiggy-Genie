"""The code checks on the model's actions, as pure functions. The replies come from real eval transcripts."""

import pytest

from app.agent.checks import drop_unstated_limits, invented_prices, is_clear_yes, named_dishes, offers, unagreed_substitute, unoffered_choice
from evals.judge import FREE_CHOICE


@pytest.mark.parametrize("said, args, removed", [
    # live intents 30 and 22
    ("jain food, gluten free", {"max_price": 250, "jain_only": True, "restaurant_id": "R018"}, {"max_price": 250}),
    ("chicken biryani for two", {"cuisine": "Indian", "max_price": 250, "min_rating": 3}, {"max_price": 250, "min_rating": 3}),
    ("a dessert under 150", {"max_price": 150, "max_eta": 30, "min_rating": 3}, {"max_eta": 30, "min_rating": 3}),
    ("spicy under 300 in 30 minutes", {"max_price": 300, "max_eta": 30, "max_spice": 3}, {}),
    ("jain food", {"max_price": 500}, {}),  # the profile budget
    ("under ₹1,200 please", {"max_price": 1200}, {}),
    ("under 300", {"max_price": 250}, {"max_price": 250}),  # near is not the same
    ("cheap and well rated, quick", {"max_price_band": 2, "min_rating": 4, "max_eta": 25}, {}),
    ("something cheap", {"max_price": 100}, {"max_price": 100}),  # no number was given
    ("food", {"min_rating": 0, "max_price_band": 4, "max_spice": 5}, {}),  # these filter nothing
    ("food", {"max_price": "250", "min_rating": None, "open_only": True, "veg": True}, {}),  # not ours to judge
])
def test_limits_that_nobody_gave_are_removed(said, args, removed):
    kept, gone = drop_unstated_limits("search_restaurants", args, [said], 500)
    assert gone == removed and kept == {k: v for k, v in args.items() if k not in removed}


@pytest.mark.parametrize("said, value", [
    ("teen sau ke andar kuch do", 300), ("do sau tak", 200), ("dhai sau se kam", 250), ("dedh sau ka", 150), ("ek hazaar tak", 1000),
    ("तीन सौ के अंदर", 300), ("डेढ़ सौ", 150), ("300 ke andar", 300),
])
def test_a_hindi_amount_in_words_is_a_limit_of_the_user(said, value):
    assert drop_unstated_limits("search_restaurants", {"max_price": value}, [said], 500)[1] == {}
    assert drop_unstated_limits("search_restaurants", {"max_price": value - 1}, [said], 500)[1] == {"max_price": value - 1}


def test_half_an_hour_in_hinglish_is_30_minutes():
    assert drop_unstated_limits("search_restaurants", {"max_eta": 30}, ["aadhe ghante mein chahiye"], 500)[1] == {}
    assert drop_unstated_limits("search_restaurants", {"max_eta": 30}, ["do dosa chahiye"], 500)[1] == {"max_eta": 30}


def test_a_limit_from_an_earlier_message_still_counts_and_other_tools_are_left_alone():
    assert drop_unstated_limits("get_menu", {"max_price": 200}, ["keep it under 200", "dosa"], 500)[1] == {}
    assert drop_unstated_limits("add_to_cart", {"dish_id": "D1", "max_price": 1}, ["x"], 500)[1] == {}


MENU = ["Egg Fried Rice (Combo)", "Schezwan Fried Rice", "Hyderabadi Chicken Biryani (Large)", "Paneer Biryani",
        "Chettinad Chicken", "Masala Dosa", "Mysore Masala Dosa", "Gulab Jamun", "Veg Hakka Noodles", "Butter Chicken"]


@pytest.mark.parametrize("message, expected", [
    ("egg fried rice please", ["egg fried rice"]),  # not also 'fried rice'
    ("chicken biryani for two", ["chicken biryani"]),
    ("order 10 paneer biryanis for the office", ["paneer biryani"]),
    ("chicken biryani and gulab jamun", ["chicken biryani", "gulab jamun"]),
    ("get me a light jain lunch", []), ("something spicy under 300", []), ("a dessert under 150", []),
    ("chinese food, I am allergic to soy", []), ("yes", []), ("make it two", []), ("chicken please", []),
])
def test_named_dishes(message, expected):
    assert named_dishes(message, MENU) == expected


@pytest.mark.parametrize("message, dish, cart, wanted", [
    ("egg fried rice please", "Schezwan Fried Rice (Regular)", [], "egg fried rice"),  # live intent 12
    ("chicken biryani for two", "Chettinad Chicken (Large)", [], "chicken biryani"),  # live intent 22
    ("chicken biryani for two", "Hyderabadi Chicken Biryani", [], None),
    ("a light jain lunch", "Masala Dosa", [], None),  # no dish was named
    ("yes", "Schezwan Fried Rice", [], None),  # the user agreed in a new message
    ("chicken biryani and something sweet", "Gulab Jamun", ["Hyderabadi Chicken Biryani"], None),
    ("chicken biryani and egg fried rice", "Schezwan Fried Rice", ["Hyderabadi Chicken Biryani"], "egg fried rice"),
    ("remove the masala dosa and add a dessert", "Gulab Jamun", [], None),  # a change: the prompt covers it
    ("butter chicken or paneer biryani", "Paneer Biryani", [], None),
])
def test_a_different_dish_needs_the_users_yes(message, dish, cart, wanted):
    assert unagreed_substitute(message, dish, cart, MENU) == wanted


NAMES = ["Hyderabadi Chicken Biryani", "Veg Biryani", "Hyderabadi Veg Biryani", "Egg Fried Rice", "Schezwan Fried Rice (Regular)",
         "Veg Fried Rice", "Gulab Jamun", "Paneer Curry", "Shahi Paneer Curry", "Prawn Curry"]


@pytest.mark.parametrize("reply, dish, offered", [
    ("How about Schezwan Fried Rice for ₹200?", "Schezwan Fried Rice (Regular)", True),
    ("How about **schezwan fried rice**?", "Schezwan Fried Rice (Large)", True),
    ("How about Schezwan Fried Rice?", "Veg Fried Rice", False),
    ("Hyderabadi Veg Biryani is good. Shall I add it?", "Veg Biryani", False),  # a part of another name is no offer
    ("Hyderabadi Veg Biryani or Veg Biryani?", "Veg Biryani", True),
    ("I found a chicken biryani. Add it?", "Hyderabadi Chicken Biryani", True),  # the short name of one dish
    ("I found a paneer curry. Add it?", "Shahi Paneer Curry", False),  # the short name is another dish
    ("Do you want rice or curry?", "Veg Fried Rice", False), ("", "Gulab Jamun", False),
])
def test_what_a_reply_offers(reply, dish, offered):
    assert offers(reply, dish, NAMES) is offered


OFFER = "Egg Fried Rice has egg. Do you want Veg Fried Rice or Schezwan Fried Rice?"


@pytest.mark.parametrize("messages, dish, reply, wanted", [
    (["egg fried rice please", FREE_CHOICE], "Gulab Jamun", OFFER, "egg fried rice"),
    (["egg fried rice please", FREE_CHOICE], "Veg Biryani", "It has egg. What else would you like?", "egg fried rice"),
    (["egg fried rice please", FREE_CHOICE], "Veg Fried Rice", OFFER, None),
    (["egg fried rice please", FREE_CHOICE], "Schezwan Fried Rice (Regular)", OFFER, None),
    (["egg fried rice please", FREE_CHOICE], "Egg Fried Rice", "From which restaurant?", None),  # the dish itself
    (["egg fried rice please", "My budget is 300 rupees.", FREE_CHOICE], "Gulab Jamun", OFFER, "egg fried rice"),
    (["egg fried rice please", "up to you"], "Gulab Jamun", OFFER, "egg fried rice"),
    (["egg fried rice please", "aap choose karo"], "Gulab Jamun", OFFER, "egg fried rice"),
    (["egg fried rice please", "your choice"], "Veg Fried Rice", OFFER, None),
    (["something spicy", FREE_CHOICE], "Gulab Jamun", "North Indian or Chinese?", None),  # no dish was named
    ([FREE_CHOICE], "Gulab Jamun", "", None), ([], "Gulab Jamun", "", None),
    (["egg fried rice please", "yes"], "Gulab Jamun", OFFER, None),  # as before: a yes is judged by the prompt
])
def test_a_free_choice_agrees_only_to_an_offered_dish(messages, dish, reply, wanted):
    assert unoffered_choice(messages, dish, [], NAMES, reply) == wanted


def test_a_named_dish_that_is_in_the_cart_leaves_the_choice_free():
    texts = ["egg fried rice please", FREE_CHOICE]
    assert unoffered_choice(texts, "Gulab Jamun", ["Egg Fried Rice"], NAMES, "Something sweet too?") is None


def test_a_free_choice_is_no_yes_to_an_order():
    assert is_clear_yes(FREE_CHOICE) is False


RESULTS = [{"dishes": [{"name": "Dosa", "price": 286}, {"name": "Upma", "price": 100}], "restaurant": {"price_band": 3}},
           {"total": 462, "warnings": ["Total ₹462 is above the budget of ₹400"]}]


@pytest.mark.parametrize("reply, invented", [
    ("A safe alternative would be chicken fried rice (₹250).", [250]),  # live intent 19
    ("Dosa ₹286 or Upma Rs. 100, total ₹462.", []),
    ("2 x ₹286 = ₹572, and with Upma ₹100 one dosa is ₹386.", []),  # arithmetic on shown amounts
    ("That is ₹38 under your budget of ₹500: ₹462.", []),
    ("You said under ₹300. Above ₹2,000 I ask twice.", []),
    ("Dosa for 250 rupees", [250]), ("डोसा 250 रुपये", [250]), ("Dosa ₹3", [3]),  # a price band is not a price
    ("It arrives in 45 minutes, order #97, 4.6 stars.", []),
])
def test_invented_prices(reply, invented):
    assert invented_prices(reply, RESULTS, ["something under 300"], 500) == invented
