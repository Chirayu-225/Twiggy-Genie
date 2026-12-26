"""The delivery time limit that the user gave, read from their words. Pure functions: no database and no HTTP.

The model never chooses this limit. A number counts only with a unit of time next to it, so a price or a
quantity is not a limit. Phrases that only talk about time ("30 minutes ago", "give me 5 minutes") do not count.
When in doubt nothing changes: the limit only filters a menu and adds a warning.
"""

import re
import unicodedata
from typing import Any

_WORD_VALUES = {
    "a": 1, "an": 1, "one": 1, "ek": 1, "two": 2, "do": 2, "three": 3, "teen": 3, "dedh": 1.5, "dhai": 2.5,
    "half": 0.5, "half an": 0.5, "half a": 0.5, "aadha": 0.5, "adha": 0.5, "aadhe": 0.5, "paun": 0.75, "pauna": 0.75,
    "sawa": 1.25, "one and a half": 1.5,
    "five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30, "thirty five": 35,
    "forty": 40, "forty five": 45, "fifty": 50, "sixty": 60, "ninety": 90,
    "paanch": 5, "panch": 5, "das": 10, "pandrah": 15, "bees": 20, "pachees": 25, "pachis": 25, "tees": 30,
    "paintees": 35, "paintis": 35, "chalis": 40, "chaalis": 40, "paintalis": 45, "pachas": 50, "pachaas": 50,
    "एक": 1, "दो": 2, "तीन": 3, "डेढ": 1.5, "ढाई": 2.5, "आधा": 0.5, "आधे": 0.5, "पौन": 0.75, "पौना": 0.75,
    "सवा": 1.25, "पांच": 5, "पाँच": 5, "दस": 10, "पंद्रह": 15, "बीस": 20, "पच्चीस": 25, "तीस": 30,
    "पैंतीस": 35, "चालीस": 40, "पैंतालीस": 45, "पचास": 50,
}
_WORDS = "|".join(sorted(map(re.escape, _WORD_VALUES), key=len, reverse=True))
_HOUR = r"(?:hours?|hrs?|ghanta|ghante|ghanton|घंटा|घंटे|घंटों)"
_MINUTE = r"(?:minutes?|mins?|mints?|mnts?|मिनट|मिनटों)"
_NUMBER = rf"(?:\d+(?:\.\d+)?|(?<!\w)(?:{_WORDS}))"
_DURATION = re.compile(
    rf"(?<![\w.])(?:(?P<quarters>three quarters|quarter) (?:of )?an hour"
    rf"|(?P<half_more>an hour and a half)"
    rf"|(?P<hours>{_NUMBER})[ -]?(?:an? )?{_HOUR}(?: (?:and )?(?P<extra>\d+) ?{_MINUTE})?"
    rf"|(?P<minutes>{_NUMBER})[ -]?{_MINUTE})(?!\w)"
)
MIN_MINUTES, MAX_MINUTES = 5, 360  # "ek minute" means "wait"; "24 hours" is about opening times

# Words next to a duration that make it something else than a limit.
_NOT_BEFORE = re.compile(
    r"(?:\b(?:not|been|waited|waiting|wait|give me|hold on|ruko|after|takes|take|taking|say|says|saying|show|shows|showing)"
    r"(?: (?:for|about|around|almost|over|like|another))?) $"
)
_NOT_AFTER = re.compile(
    r"^(?: (?:ago|late|pehle|phle|baad|pahle|ruko|ruk|wait|passed|noodles?|maggi)\b| पहले| बाद| रुको"
    r"| (?:ho ga(?:ya|ye|yi)|ho chuk|hogaye|hogaya|se wait|se intezaar|से इंतज़ार|हो गए|हो गया)"
    r"| (?:is |was )?(?:too long|too slow|too much time|bahut der|bahut zyada))"
)
_MINIMUM_ORDER = re.compile(r"^ (?:order|amount|value|spend)\b")  # "300 min order" is a price
_CANCEL = re.compile(
    r"\bno (?:time limit|rush|hurry)\b|\bany (?:time|duration) (?:is )?(?:fine|ok|okay|works)\b|\btake your time\b"
    r"|\btime (?:limit )?(?:does ?nt|does not|dont|is not|isnt) (?:matter|important|an issue|a problem)\b"
    r"|\b(?:remove|forget|ignore|cancel|drop|skip|clear) (?:(?:the|my|that|this) )?"
    r"(?:delivery )?(?:time limit|time restriction|limit on time|(?:\d+ ?)?(?:minute|min|hour) limit)\b"
    r"|\b(?:forget|ignore) (?:about )?the time\b"
    r"|\b(?:dont|do not) (?:care|mind) (?:about (?:the )?time|how long)\b|\bdoes ?nt (?:matter )?how long\b"
    r"|\b(?:ok|okay|fine) if (?:it )?takes? longer\b|\bcan take longer\b"
    r"|\bjaldi (?:ki (?:zarurat|jarurat) )?(?:nahi|nahin|nhi|nai)\b|\b(?:koi|no) jaldi (?:nahi|nahin|nhi)\b"
    r"|\b(?:time|der|late) (?:ki koi (?:dikkat|baat|tension) (?:nahi|nahin|nhi)|(?:ho )?(?:jaye |jae )?(?:to )?bhi chalega)\b"
    r"|\bkitna bhi (?:time|der)\b|\btime limit (?:hata|hatao|hta|remove|cancel|nahi)\b"
    r"|कोई जल्दी नहीं|जल्दी नहीं है|समय की कोई (?:बात|दिक्कत) नहीं"
)
_CLAUSE = re.compile(r"(?<!\d)\.|\.(?!\d)|[,;!?।\n]|\bbut\b|\blekin\b|\bmagar\b|\bलेकिन\b")


def _value(word: str) -> float:
    return _WORD_VALUES[word] if word in _WORD_VALUES else float(word)


def _minutes(found: re.Match[str]) -> int:
    if found["quarters"]:
        return 45 if found["quarters"].startswith("three") else 15
    if found["half_more"]:
        return 90
    if found["hours"]:
        return round(_value(found["hours"]) * 60) + int(found["extra"] or 0)
    return round(_value(found["minutes"]))


def _clause_limit(clause: str) -> int | None:
    """The limit that this clause gives. Of "30 to 40 minutes" or two limits, the last one counts."""
    limit = None
    for found in _DURATION.finditer(clause):
        before, after = clause[: found.start()], clause[found.end():]
        if _NOT_BEFORE.search(before) or _NOT_AFTER.search(after):
            continue
        minutes = _minutes(found)
        if minutes >= 100 and found[0].endswith(" min") and _MINIMUM_ORDER.search(after):
            continue
        if MIN_MINUTES <= minutes <= MAX_MINUTES:
            limit = minutes
    return limit


def time_limit(messages: list[str]) -> tuple[int | None, bool]:
    """(limit in minutes, cancelled). The latest message that says something about it wins."""
    limit, cancelled = None, False
    for message in messages:
        text = unicodedata.normalize("NFKC", message).replace("\u093c", "").replace("'", "").replace("’", "").lower()
        for clause in _CLAUSE.split(text):
            clause = " ".join(clause.split())
            if _CANCEL.search(clause):
                limit, cancelled = None, True
            elif (new := _clause_limit(clause)) is not None:
                limit, cancelled = new, False
    return limit, cancelled


def apply_time_limit(tool: str, args: dict[str, Any], removed: dict[str, Any], limit: int | None,
                     cancelled: bool) -> tuple[dict[str, Any], dict[str, Any]]:
    """Put the user's limit into a tool call, in place of whatever the model sent.

    get_menu and preview_order get exactly the user's limit, or none. search_restaurants keeps its own
    max_eta rules (checks.py), unless the user gave or cancelled a limit and the model sent a value."""
    if tool == "search_restaurants":
        if ("max_eta" not in args and "max_eta" not in removed) or (limit is None and not cancelled):
            return args, removed
    elif tool not in ("get_menu", "preview_order"):
        return args, removed
    args = {k: v for k, v in args.items() if k != "max_eta"}
    removed = {k: v for k, v in removed.items() if k != "max_eta"}
    return args if limit is None else args | {"max_eta": limit}, removed
