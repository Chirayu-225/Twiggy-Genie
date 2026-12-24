"""Checks on what the model does, as pure functions: no database and no HTTP.

Only facts that code can decide are checked here. Rules about meaning (is this an offer to relax an
allergy? is this name invented?) are in the system prompt, because a text match would often be wrong.
"""

import re
import unicodedata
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


_UNITS = {"ek": 1, "dedh": 1.5, "do": 2, "dhai": 2.5, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6,
          "saat": 7, "aath": 8, "nau": 9, "एक": 1, "डेढ": 1.5, "दो": 2, "ढाई": 2.5, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5,
          "छह": 6, "सात": 7, "आठ": 8, "नौ": 9}
_SCALES = {"sau": 100, "सौ": 100, "hazaar": 1000, "hazar": 1000, "hajar": 1000, "हजार": 1000}
_SPOKEN = re.compile(rf"(?<!\w)({'|'.join(_UNITS)})\s+({'|'.join(_SCALES)})(?!\w)")
_HALF_HOUR = re.compile(r"\b(?:aadha|adha|aadhe|half an)\s+(?:ghanta|ghante|hour)\b|आधा घंटा|आधे घंटे")


def numbers(text: str) -> set[int]:
    """Numbers in digits, and Hindi amounts in words: "teen sau" (300), "dhai sau" (250), "aadha ghanta" (30 minutes)."""
    found = {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text)}
    said = unicodedata.normalize("NFKC", text).replace("\u093c", "").lower()
    found |= {int(_UNITS[unit] * _SCALES[scale]) for unit, scale in _SPOKEN.findall(said)}
    return found | ({30} if _HALF_HOUR.search(said) else set())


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


# ---------- a different dish in place of the one that the user named ----------

# The user talks about a change or an exception, so a dish in the text may not be the one they want.
CHANGE_WORDS = re.compile(r"\b(not|instead|remove|replace|swap|cancel|without|except|don'?t)\b|\bother than\b", re.I)


def words(text: str) -> list[str]:
    """Lower-case words without a plural s, so 'biryanis' equals 'biryani'."""
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
            for w in re.findall(r"[a-z]+", text.lower())]


def base_name(dish: str) -> str:
    return dish.split(" (")[0]


def named_dishes(message: str, menu_names: Iterable[str]) -> list[str]:
    """Dishes that the message names: a full dish name from the menus, or its last two words
    ('chicken biryani' for 'Hyderabadi Chicken Biryani'). Only the longest match of each is kept."""
    phrases = set()
    for name in menu_names:
        parts = words(base_name(name))
        phrases.add(" ".join(parts))
        if len(parts) > 2:
            phrases.add(" ".join(parts[-2:]))
    text = f" {' '.join(words(message))} "
    found = [p for p in phrases if p and f" {p} " in text]
    return sorted(p for p in found if not any(p != q and f" {p} " in f" {q} " for q in found))


def unagreed_substitute(message: str, dish: str, cart: Iterable[str], menu_names: Iterable[str]) -> str | None:
    """The dish that the user named and did not get, if adding `dish` would replace it without asking.
    None if the user named no dish, the dish fits, or each named dish is already in the cart."""
    if CHANGE_WORDS.search(message):
        return None
    named = named_dishes(message, menu_names)

    def is_a(name: str, phrase: str) -> bool:
        return set(phrase.split()) <= set(words(base_name(name)))

    if any(is_a(dish, phrase) for phrase in named):
        return None
    in_cart = list(cart)
    return next((p for p in named if not any(is_a(c, p) for c in in_cart)), None)


# "You choose": the user names no dish, so unagreed_substitute sees nothing to compare.
LEAVES_CHOICE = re.compile(r"\b(?:you|u|aap|tum)\s+(?:can\s+|may\s+|hi\s+)?(?:choose|pick|select|decide|chuno|chun)\b"
                           r"|\b(?:your|ur)\s+(?:choice|pick)\b|\bup\s+to\s+you\b", re.I)


def offers(reply: str, dish: str, menu_names: Iterable[str]) -> bool:
    """True if the reply names this dish. "Hyderabadi Veg Biryani" in the reply does not offer "Veg Biryani"."""
    names = [words(base_name(name)) for name in menu_names]
    own = words(base_name(dish))
    found = named_dishes(reply, [" ".join(n) for n in names])
    if " ".join(own) in found:
        return True
    text = f" {' '.join(words(reply))} "
    for phrase in sorted(found, key=len, reverse=True):
        text = text.replace(f" {phrase} ", "  ")
    if own and f" {' '.join(own)} " in text:
        return True
    short = " ".join(own[-2:])  # "chicken biryani" for "Hyderabadi Chicken Biryani", if no other dish has that full name
    return len(own) > 2 and short in found and own[-2:] not in names


def unoffered_choice(messages: list[str], dish: str, cart: Iterable[str], menu_names: Iterable[str],
                     last_reply: str) -> str | None:
    """The dish that the user asked for earlier, if the latest message leaves the choice to Genie and `dish` is
    neither that dish nor one that Genie's last reply named. "You choose" agrees to an offer, not to any dish."""
    menu = list(menu_names)
    if not messages or not LEAVES_CHOICE.search(messages[-1]) or named_dishes(messages[-1], menu):
        return None
    request = next((m for m in reversed(messages[:-1]) if named_dishes(m, menu)), None)
    wanted = unagreed_substitute(request, dish, cart, menu) if request else None
    return wanted if wanted and not offers(last_reply, dish, menu) else None


# ---------- prices that no tool returned ----------

AMOUNT = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*(\d[\d,]*)|(\d[\d,]*)\s*(?:₹|/-|\b(?:rupees?|rs)\b|रुपये|रुपए)", re.I)


def amounts(text: str) -> list[int]:
    return [int((a or b).replace(",", "")) for a, b in AMOUNT.findall(text)]


def money_in(data: Any) -> set[int]:
    """Every amount in a tool result: number fields for a price, total or budget, and amounts inside text."""
    if isinstance(data, dict):
        found = {v for k, v in data.items() if type(v) is int and k != "price_band"
                 and any(word in k for word in ("price", "total", "budget"))}
        return found.union(*(money_in(v) for v in data.values()))
    if isinstance(data, list):
        return set().union(*(money_in(v) for v in data))
    return set(amounts(data)) if isinstance(data, str) else set()


def invented_prices(reply: str, tool_results: Iterable[Any], user_texts: Iterable[str], budget: int | None) -> list[int]:
    """Amounts in the reply that no tool returned and the user did not say. Simple arithmetic on the other
    amounts in the reply is allowed: a price times 1 to 20, or a sum or difference of two of them."""
    known = {2000} | ({budget} if budget else set())  # 2000: the second-confirmation limit
    known = known.union(*(money_in(r) for r in tool_results), *(numbers(t) for t in user_texts))
    shown = amounts(reply)
    base = {a for a in shown if a in known} | ({budget} if budget else set())
    derived = {a * n for a in base for n in range(1, 21)}
    derived |= {x + y for x in base for y in base} | {abs(x - y) for x in base for y in base}
    return sorted({a for a in shown if a not in known and a not in derived})


# ---------- a clear yes to the order ----------

# An allow list: the whole message must be made of these phrases, with at least one from YES. So a "no", a
# question, a change, a condition or any unknown word makes the answer False, and Genie asks again.
# "Yes" in Hindi letters is here too. Nukta dots and letter case do not matter (see _yes_words).
_YES = """yes|yeah|yep|yup|y|sure|confirm|confirmed|i agree|agreed|absolutely|definitely|certainly|of course|proceed
go ahead|go for it|do it|place it|place order|place the order|place my order|place this order|order it|order this|order now
haan|haa|han|haanji|hanji|ha ji|ji ha|bilkul|zaroor|zarur|jaroor|kar do|kardo|karo|kar dijiye|kar dijie|kar dena
hn|hnji|hanjii|kar de|karde|kar dein|kr do|krdo|kr de|krde|bhejo|bhej do|mangwa lo|manga lo|mangao|mangwao|manzoor|manjoor
laga do|mangwa do|manga do
हाँ|हां|यस|कन्फर्म|बिल्कुल|बिलकुल|ज़रूर|कर दो|करदो|करो|कर दीजिए|कर दीजिये|लगा दो|मंगवा दो|मँगवा दो|कर दे|भेजो|भेज दो|मंगा लो|मंगवा लो|मंजूर"""
# These may stand next to a yes, but are not one. "ok", "fine", "theek hai" and "ha" can also mean only
# "I have read it", and "ok thanks" often ends a chat, so alone they are not enough to spend money.
_WITH_YES = """ok|okay|okey|k|alright|fine|good|great|perfect|cool|nice|correct|looks good|all good|really|please|pls|plz
thanks|thank you|thx|now|i|i do|i am|im|it|its|it is|this|that|thats|the|my|order|the order|for|total|amount|high total
sir|bro|bhai|bhaiya|yaar|genie|ji|ha|theek hai|thik hai|theek|thik|sahi|sahi hai|accha|acha|achha|chalega|pakka|ab|abhi
isko|ise|ye|yeh|shukriya|dhanyavaad
place|book|done|final|chalo|hai|h|isse|isi ko|yahi|yahi chahiye|ka|ke liye|main|mai|mujhe|karta hoon|karta hu|karti hoon|karti hu
जी|हा|ओके|ठीक है|ठीक|सही है|अच्छा|प्लीज़|ऑर्डर|आर्डर|भाई|यह|ये|इसे|इसको|अभी|अब|धन्यवाद|शुक्रिया|चलो|है|यही|यही चाहिए|मैं|मुझे|करता हूँ|करती हूँ|का"""
_PLAIN_MARKS = set(".,!;:-–—…।~*\"“”()")  # "?" and "/" are not here, so a question or "yes/no" fails
_HAPPY_EMOJI = set("👍👌✅✔🙏🙂😊😀😃😄😁😋🎉❤")
_CURRENCY = {"₹", "rs", "inr", "rupees", "rupee", "रुपये", "रुपए"}


def _yes_words(text: str) -> list[str] | None:
    """Lower-case words, or None if the text has a character that a plain yes does not have."""
    text = re.sub(r"(?<=\d),(?=\d)", "", unicodedata.normalize("NFKC", text).lower())
    out = []
    for char in text:
        kind = unicodedata.category(char)
        if char in "'’\u093c" or char in "\ufe0f\u200c\u200d" or 0x1F3FB <= ord(char) <= 0x1F3FF:
            continue  # apostrophe, nukta, invisible joiners, emoji skin tones
        if char == "₹":
            out.append(" ₹ ")
        elif kind[0] in "LMN":
            out.append(char)
        elif char.isspace() or char in _PLAIN_MARKS or char in _HAPPY_EMOJI:
            out.append(" ")
        else:
            return None
    return ["yes" if re.fullmatch(r"y+e+s+", w) else w for w in "".join(out).split()]


def _phrases(source: str) -> set[tuple[str, ...]]:
    return {tuple(_yes_words(phrase) or ()) for phrase in re.split(r"[|\n]", source)}


YES_PHRASES, WITH_YES_PHRASES = _phrases(_YES), _phrases(_WITH_YES)
_LONGEST = max(map(len, YES_PHRASES | WITH_YES_PHRASES))


def is_clear_yes(message: str, total: int | None = None) -> bool:
    """True only if the whole message agrees to the order. A number must be the total of the preview:
    "yes, ₹2058" can agree, but "yes, 2" is a change. False when in doubt."""
    found = _yes_words(message)
    if not found:
        return False
    kept = []
    for word in found:
        if word.isdecimal():
            if total is None or int(word) != total:
                return False
        elif word not in _CURRENCY:
            kept.append(word)
    # reached[i]: the first i words are all known phrases; the value says if one of them was a yes
    reached: dict[int, bool] = {0: False}
    for start in range(len(kept)):
        if start not in reached:
            continue
        for end in range(start + 1, min(start + _LONGEST, len(kept)) + 1):
            phrase = tuple(kept[start:end])
            if phrase in YES_PHRASES or phrase in WITH_YES_PHRASES:
                reached[end] = reached.get(end, False) or reached[start] or phrase in YES_PHRASES
    return reached.get(len(kept), False)
