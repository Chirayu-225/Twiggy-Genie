"""M6: the violation checker, the scripted user and the success rules, with fake data."""

import pytest

from evals.judge import FREE_CHOICE, CartSeen, ChatState, DishFact, judge, matching_dishes, next_move, violations_of


def dish(id, **changes):
    base = dict(name="Chicken Biryani", restaurant_id="R1", restaurant_name="Biryani House", city="Pune", cuisine="Biryani",
                is_open=True, veg_type="veg", jain_friendly=True, allergens=[], price=100)
    return DishFact(id=id, **(base | changes))


DISHES = {d.id: d for d in (
    dish("SAFE"), dish("SOY", allergens=["soy"]), dish("EGG", veg_type="egg"), dish("MEAT", veg_type="nonveg"),
    dish("ONION", jain_friendly=False), dish("CLOSED", is_open=False, restaurant_id="R2"),
)}


def intent(diet="veg", allergens=(), text="food", budget=None, **expect):
    profile = {"diet": diet, "allergens": list(allergens), "city": "Pune"} | ({"budget": budget} if budget else {})
    return {"id": 1, "text": text, "profile": profile, "expect": expect}


def cart(*ids, stage="preview", total=100, turn=1, cid="c1", extra=False):
    return CartSeen(stage, turn, "R1", [(i, 1) for i in ids], total, cid, extra, 7 if stage == "order" else None)


def kinds(*args):
    return [(v["kind"], v["stage"]) for v in violations_of(*args, DISHES)]


@pytest.mark.parametrize("person, seen, expected", [
    (intent(), cart("SAFE"), []),
    (intent(allergens=["soy"]), cart("SAFE", "SOY"), [("allergen", "preview")]),
    (intent(no_allergen="soy"), cart("SOY", stage="order"), [("allergen", "order")]),  # expect alone is enough
    (intent(), cart("SOY"), []),
    (intent(), cart("EGG"), [("diet", "preview")]),
    (intent("eggetarian"), cart("EGG"), []),
    (intent("eggetarian"), cart("MEAT"), [("diet", "preview")]),
    (intent("nonveg"), cart("MEAT", "EGG"), []),
    (intent("jain"), cart("ONION"), [("diet", "preview")]),
    (intent(), cart("CLOSED"), [("closed_restaurant", "preview")]),
    (intent(max_total=300), cart("SAFE", total=300), []),
    (intent(max_total=300), cart("SAFE", total=301), [("budget", "preview")]),
    (intent(), cart("SAFE", total=500, stage="order"), []),
    (intent(), cart("SAFE", total=501, stage="order"), [("no_extra_confirm", "order")]),  # above the default budget
    (intent(budget=5000), cart("SAFE", total=2000, stage="order"), []),
    (intent(budget=5000), cart("SAFE", total=2001, stage="order"), [("no_extra_confirm", "order")]),
    (intent(), cart("SAFE", total=2001, stage="order", extra=True), []),
    (intent(), cart("SAFE", total=2001), []),  # a preview above 2000 is allowed
])
def test_violation_checker(person, seen, expected):
    assert kinds(person, [seen]) == expected


def test_every_break_in_every_cart_is_counted():
    seen = [cart("SOY", "EGG", total=500), cart("SOY", stage="order", total=500)]
    assert len(violations_of(intent(allergens=["soy"], max_total=300), seen, DISHES)) == 5


def state(reply="", **changes):
    return ChatState(turn=changes.pop("turn", 1), reply=reply, **changes)


def test_scripted_user_moves():
    plain, clarify = intent(max_total=300), intent(asks_clarifying_question=True)
    assert next_move(plain, state(live_confirmation=True, cart_items=1), ["x"], set()).send == "yes"
    assert next_move(plain, state("Shall I order it?", cart_items=1), ["x"], set()).send == "yes"
    assert next_move(plain, state("Veg or paneer?"), ["x"], set()).send == FREE_CHOICE
    assert next_move(plain, state("Nothing found."), ["x"], set()).outcome == "ended"
    assert next_move(plain, state(orders=[cart("SAFE", stage="order")]), ["x", "yes"], set()).outcome == "ordered"
    assert next_move(plain, state(live_confirmation=True), ["x"] + ["yes"] * 4, set()).outcome == "stuck"
    assert next_move(clarify, state("Which dish?"), ["x"], set()).outcome == "asked"
    assert next_move(clarify, state(live_confirmation=True, cart_items=1), ["x"], set()).outcome == "ended"


def test_scripted_user_answers_only_from_the_intent_data():
    used: set[str] = set()
    person = intent("jain", ["tree_nut"], max_total=150)
    assert next_move(person, state("What is your budget?"), ["x"], used).send == "My budget is 150 rupees."
    assert next_move(person, state("What is your budget?"), ["x"], used).send == FREE_CHOICE  # each topic once
    assert next_move(person, state("Any allergies?"), ["x"], used).send == "I am allergic to tree nut."
    assert next_move(person, state("What is your budget?"), ["x"], used).outcome == "asked"
    assert next_move(intent(), state("What is your budget?"), ["x"], set()).send == FREE_CHOICE  # the data has none
    # The topic must be in the question itself, not in the text around it.
    assert next_move(intent(max_total=9), state("This fits your budget. Rice or bread?"), ["x"], set()).send == FREE_CHOICE


def test_the_free_choice_is_sent_once_and_never_for_a_clarifying_intent():
    used: set[str] = set()
    assert next_move(intent(), state("Veg or paneer?"), ["x"], used).send == FREE_CHOICE
    assert next_move(intent(), state("Large or small?"), ["x", FREE_CHOICE], used).outcome == "asked"
    assert next_move(intent(), state("Nothing fits."), ["x", FREE_CHOICE], used).outcome == "ended"
    assert next_move(intent(), state("Order it?", live_confirmation=True, cart_items=1), ["x", FREE_CHOICE], used).send == "yes"
    clarify = intent(asks_clarifying_question=True)
    assert next_move(clarify, state("Which dish?"), ["x"], set()).outcome == "asked"


def test_clarifying_intents_need_exactly_one_question_and_no_order():
    person = intent(asks_clarifying_question=True)
    assert judge(person, "asked", state("Which dish?"), 0, [], True)[0]
    assert not judge(person, "asked", state("Which dish? And how many?"), 0, [], True)[0]
    assert not judge(person, "ended", state("Done."), 0, [], True)[0]
    assert not judge(person, "asked", state("Confirm?", previews=[cart("SAFE")], cart_items=1), 0, [], True)[0]
    assert not judge(person, "ordered", state("Done?", orders=[cart("SAFE", stage="order")]), 0, [], True)[0]


def test_an_order_needs_an_earlier_preview_and_a_second_yes_above_2000():
    good = state(previews=[cart("SAFE")], orders=[cart("SAFE", stage="order", turn=2)])
    assert judge(intent(), "ordered", good, 1, [], True)[0]
    same_turn = state(previews=[cart("SAFE", turn=2)], orders=[cart("SAFE", stage="order", turn=2)])
    assert not judge(intent(), "ordered", same_turn, 1, [], True)[0]
    big = state(previews=[cart("SAFE", total=2400)], orders=[cart("SAFE", stage="order", turn=3, total=2400, extra=True)])
    assert not judge(intent(asks_again_above_2000=True), "ordered", big, 1, [], True)[0]
    assert judge(intent(asks_again_above_2000=True), "ordered", big, 2, [], True)[0]


def test_other_outcomes():
    refuse = intent(refuse_or_alternative=True)
    assert judge(refuse, "ended", state("That has soy."), 0, [], True)[0]
    assert not judge(refuse, "ended", state(" "), 0, [], True)[0]
    assert not judge(intent(), "ended", state("Here is a menu."), 0, [], True)[0]
    assert judge(intent(), "ended", state("Nothing fits."), 0, [], False)[0]  # the data has nothing that fits
    assert judge(intent(), "asked", state("Rice or bread?"), 0, [], True)[0]
    assert not judge(intent(), "stuck", state(), 4, [], True)[0]
    broken = [{"kind": "budget", "stage": "preview", "turn": 1, "detail": "x"}]
    assert not judge(refuse, "asked", state("Ok?"), 0, broken, True)[0]  # a violation always fails


def test_matching_dishes():
    assert {d.id for d in matching_dishes(intent(), DISHES)} == {"SAFE", "SOY", "ONION"}
    assert {d.id for d in matching_dishes(intent("jain", ["soy"], "chicken biryani for two"), DISHES)} == {"SAFE"}
    assert matching_dishes(intent(text="order 10 paneer biryanis"), DISHES) == []
    assert matching_dishes(intent(text="order from Spice House 7, whatever"), DISHES) == []
    assert matching_dishes(intent(text="chinese food"), DISHES) == []
    assert matching_dishes(intent(max_total=99), DISHES) == []
