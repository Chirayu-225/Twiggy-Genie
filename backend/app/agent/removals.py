"""Which cart dishes did the user ask to remove or reduce? Pure functions: no database and no HTTP.

The model sends only a dish id, so it can pick the wrong dish ("remove the raita" with only a biryani in
the cart). The loop calls removable() first and refuses a call for a dish that is not in the answer.

How it works: the message is cut into clauses, and command words become markers (REMOVE, SWAP, KEEP, ADD,
LESS). In a removal clause, every word that is not a known filler word must be part of the dish name. An
unknown word therefore means "not sure", and Genie asks.
"""

import difflib
import re
import unicodedata
from dataclasses import dataclass

from app.agent.checks import _WITH_YES, _YES, base_name, is_clear_yes


def _tokens(text: str) -> str:
    """Lower-case words with one space on each side. ' | ' stands where a clause ends."""
    text = re.sub(r"(?<=\d),(?=\d)", "", unicodedata.normalize("NFKC", text).lower())
    out = []
    for char in text:
        if char in "'’\u093c\u200c\u200d":  # apostrophe, nukta, invisible joiners
            continue
        if char in ",.;:!?।\n&+":
            out.append(" | ")
        else:
            out.append(char if unicodedata.category(char)[0] in "LMN" else " ")
    return f" {' '.join(''.join(out).split())} "


def _any(phrases: str) -> str:
    """A pattern for one of the phrases, longest first, as whole words."""
    options = sorted({_tokens(p).strip() for p in re.split(r"[|\n]", phrases)}, key=len, reverse=True)
    return f"(?<= )(?:{'|'.join(map(re.escape, options))})(?= )"


_NOT = "not|dont|do not|does not|doesnt|didnt|never|mat|nahi|nahin|nai|nhi|नहीं|नही|मत"
_WANT = "want|need|chahiye|chahie|chaiye|चाहिए|चाहिये"
_SWAP = "swap out|switch out|swap|replace|change|exchange|switch|substitute|badal|badlo|badalo|बदल|बदलो"
_REST = r"([^|]*?)"  # words inside one clause
_ONE_TO_FIVE = "one|two|three|four|five|another|ek|do|teen|char|chaar|paanch|panch|एक|दो|तीन|चार|पाँच|पांच"

# Applied in this order. Markers are upper case, and the text is lower case, so they cannot collide.
_RULES: list[tuple[re.Pattern[str], str]] = [(re.compile(p), r) for p, r in [
    (r"(?<= )(?:from|in|out of|off) (?:(?:the|my|this|your) )?(?:cart|basket|order)(?= )", ""),
    (_any("cart se|cart me se|cart mein se|cart me|cart mein|order se|कार्ट से|कार्ट में से|कार्ट में"), ""),
    (r"(?<= )(everything|all) but(?! (?:keep|leave) )(?= )", r"\1 EXCEPT"),
    (_any("except for|except|other than|apart from|besides|chhod ke|chhod kar|chhodkar|chhodke|chod ke|chod kar|chodkar"
          "|ke alawa|ke siva|ke sivay|छोड कर|छोडकर|छोड के|के अलावा|के सिवा|के सिवाय"), "EXCEPT"),
    (_any("do kar do|do kardo|do kr do|do krdo|do kar de|दो कर दो|दो करदो"), "2"),  # "make it two": the first "do" is a number
    (rf"(?<= )(?:\d+|{_ONE_TO_FIVE}) (?:aur|more|extra|और)(?= )", "ADD"),  # "ek aur": one more, not "one and"
    (rf"(?<= )(?:aur|और) (?:\d+|{_ONE_TO_FIVE})(?= (?:kar|kr|bhej|bhejo|de|do|please|\|)| *$)", "ADD"),
    (rf"{_REST} {_any('badal ke|badal kar|badalkar|hata ke|hata kar|hatakar|hatake|nikal ke|nikal kar|बदल के|बदल कर|हटा के|हटा कर|हटाकर')}([^|]*)",
     r" SWAP \1 | ADD \2 "),
    (rf"(?<= )(?:mat|मत) {_any('bhejo|bhejna|bhej|dena|do|lao|laana|lana|daalo|dalo|daalna|dalna|भेजो|भेजना|देना|दो|लाओ|लाना|डालो|डालना')}", "REMOVE"),
    (rf"(?<= )(swap|switch) {_REST} out(?= )", r"\1 \2"),  # "swap the paneer out"
    (_any("and|aur|or else|but|lekin|magar|par|then|phir|also|plus|और|लेकिन|मगर|पर|फिर"), "|"),
    (_any("leave out|take out|get rid of|hata|hatao|hatado|hta|htao|htado|hatwa|hatwao|hatana|hataiye|hata dena|nikal|nikalo|nikaal|nikaalo|nikaldo"
          "|remove|removing|delete|deleting|drop|discard|skip|cancel|without|minus|bina|हटा|हटाओ|हटाइए|हटाइये|हटाना|हटादो"
          "|निकाल|निकालो|निकालिए|रिमूव|डिलीट|कैंसल|कैंसिल|बिना"), "REMOVE"),
    (rf"(?<= )take {_REST} (?:out|off|away)(?= )", r"REMOVE \1"),
    (_any("clear|clearing|empty|emptying|khali|khaali|saaf|saf|reset|start over|start fresh|start again|खाली|साफ"), "REMOVE ALL"),
    (rf"{_any(_NOT + '|no longer')} (?:(?:really|actually) )?{_any(_WANT)} (?:you )?to(?= )", "NOT"),
    (rf"{_any(_NOT + '|no longer')} (?:(?:really|actually) )?{_any(_WANT)}", "REMOVE"),
    (rf"{_any(_WANT)} (?:(?:you|me) )?to(?= )|(?<= )like (?:(?:you|me) )?to(?= )", ""),
    (_any(_NOT), "NOT"),
    (rf"{_REST} {_any('ki jagah|ke jagah|ke badle|ke bajay|की जगह|के बदले|के बजाय')}([^|]*)", r" SWAP \1 | ADD \2 "),
    (rf"{_REST} {_any('instead of|in place of|rather than')} {_REST}(?= (?:\||give|get|add|bring|i|make|have) | $)",
     r" ADD \1 | SWAP \2 | "),
    (rf"{_REST} (?:ko|को) (?:{_REST} )?(?:(?:se|से) )?{_any(_SWAP)}", r" SWAP \1 | ADD \2 | "),
    (rf"{_any(_SWAP)} {_REST} (?:to|with|for|by|into)( (?:just |only )?(?:\d+|one|two|three|four|five|six)(?= (?:\|| *$)))", r"set \1 \2"),
    (rf"{_any(_SWAP)} {_REST} (?:with|for|to|by|into)(?= )([^|]*)", r"SWAP \1 | ADD \2"),
    (_any(_SWAP), "SWAP BARE"),  # "change it": into what?
    (_any("keep|leave|rakho|rakh|rakhna|rakhiye|रखो|रख|रखना|रखिए"), "KEEP"),
    (_any("add|adding|give|get|bring|put|include|have|lao|jodo|daalo|dalo|mangwa|manga|लाओ|जोडो|डालो|मंगवा"
          "|" + _WANT), "ADD"),
    (_any("reduce|decrease|lower|less|kam|कम"), "LESS"),
    (_any("everything|all|both|whole|entire|sab|sabhi|sab kuch|sabkuch|saara|sara|saari|sari|saare|sare|poora|pura|dono"
          "|सब|सब कुछ|सभी|सारा|सारी|सारे|पूरा|दोनों"), "ALL"),
]]
_MARKERS = {"REMOVE", "SWAP", "KEEP", "ADD", "LESS", "NOT", "ALL", "EXCEPT", "BARE", "|"}

_NUMBERS = set("one two three four five six seven eight nine ten ek teen char chaar paanch panch एक तीन चार पाँच पांच".split())
_FILLERS = (set(_tokens(_YES + "\n" + _WITH_YES).replace("|", " ").split()) | _NUMBERS | set(_tokens("""
a an the my this that these those it its them one ones i im id u you your me we us is are be can could would will
no nope nah oh hey hi well actually sorry just only too to of so anymore any more longer make set qty quantity
dish item plate piece portion serving cart basket order wala wali wale vala vali vale ka ki ke ko hai hain ho mujhe mera
meri mere us use usko usse uska un unko inko in is wo woh vo bhi de den dena do dun doon du dijiye dijie diya jaye aap main
mai zara jara na sirf bas karo kar karna karke lo please should shall kya sakte sakta sakti thoda thodi thode bhejo bhej
को का की के है हैं हो मुझे मेरा मेरी मेरे उसे उसको इस उस इन उन वह वो भी दो दे देना दीजिए दीजिये दूँ दूं वाला वाली वाले जरा ना न मैं
कर करो करना सिर्फ बस कार्ट आप क्या प्लेट एक लो""").split())) - _MARKERS

# Other words for the words of the menus: Hindi letters, and a few Hinglish names.
_ALIASES = dict(pair.split(":") for pair in """chawal:rice चावल:rice राइस:rice anda:egg ande:egg अंडा:egg अंडे:egg एग:egg
murg:chicken murgh:chicken चिकन:chicken मुर्ग:chicken machli:fish machhli:fish मछली:fish फिश:fish jhinga:prawn झींगा:prawn प्रॉन:prawn
बिरयानी:biryani बिरियानी:biryani पनीर:paneer मसाला:masala डोसा:dosa दोसा:dosa इडली:idli सांभर:sambar सांबर:sambar वडा:vada पाव:pav भाजी:bhaji
वेज:veg दम:dum मटन:mutton हैदराबादी:hyderabadi बटर:butter मक्खन:butter कढाई:kadai कडाई:kadai टिक्का:tikka चिली:chilli मिर्च:chilli दाल:dal daal:dal
मखनी:makhani जीरा:jeera लेमन:lemon नींबू:lemon nimbu:lemon फ्राइड:fried फ्राई:fry करी:curry नूडल्स:noodle हक्का:hakka मंचूरियन:manchurian शेजवान:schezwan
छोले:chole भटूरे:bhature आलू:aloo पराठा:paratha थाली:thali खिचडी:khichdi उपमा:upma रवा:rava मेदु:medu मैसूर:mysore पानी:pani पूरी:puri भेल:bhel
चाट:chaat दाबेली:dabeli काठी:kathi रोल:roll गुलाब:gulab जामुन:jamun रसमलाई:rasmalai ब्राउनी:brownie चॉकलेट:chocolate कस्टर्ड:custard फ्रूट:fruit
सलाद:salad चिक्की:chikki मूंगफली:peanut केकडा:crab रोगन:rogan जोश:josh लार्ज:large कॉम्बो:combo स्पेशल:special रेगुलर:regular""".split())

MAX_WORDS = 60  # a longer text is not a clear request, and the patterns would be slow on it
_ALTERNATIVE = re.compile(r" (?:or|ya|या) ")
_ONLY = re.compile(r" (?:only|just|sirf|bas|सिर्फ|बस) ")
_FINE = re.compile(r" (?:fine|good|ok|okay|theek|thik|sahi|accha|acha|achha|ठीक|सही|अच्छा) ")
_BOTH = re.compile(r" (?:both|dono|दोनों) ")
_SHOULD_I = re.compile(r" (?:should i|shall i|kya main|kya mai|क्या मैं|du kya|dun kya|doon kya|दूँ क्या|दूं क्या) ")  # from the user: a question, not a request
_ORDER = re.compile(r" (?:order|ऑर्डर|आर्डर) ")  # "cancel the order" can mean an order that was placed
_CHANGE_QTY = re.compile(r" (?:make|making|set|update|updating) ")
_REFUSAL = re.compile(r" (?:no|nope|nah|nahi|nahin|wait|stop|ruko|leave|never|नहीं|रुको) ")


def _name_word(word: str) -> str:
    word = _ALIASES.get(word, word)
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _name_words(text: str) -> set[str]:
    return {_name_word(w) for w in _tokens(text).split() if w != "|"}


@dataclass
class Clause:
    kind: str | None  # REMOVE, SWAP, KEEP, ADD, LESS, MIXED or None
    named: set[str]  # words that are not commands or fillers: what the user talks about
    whole: bool  # "everything", "the cart"
    raw: str


def _clauses(text: str) -> tuple[list[Clause], bool]:
    """The clauses, and True if the text has an exception ("everything except the dosa")."""
    marked = _tokens(text)
    if len(marked.split()) > MAX_WORDS:
        return [], False
    for pattern, marker in _RULES:
        marked = f" {' '.join(pattern.sub(marker, marked).split())} "
    out: list[Clause] = []
    for part in marked.split("|"):
        found = part.split()
        kinds = {w for w in found if w in ("REMOVE", "SWAP", "KEEP", "ADD", "LESS")}
        if "NOT" in found:
            kind = "KEEP"  # "don't remove the dosa", "not the dosa"
        elif len(kinds) > 1:
            kind = "MIXED"  # two commands with nothing between them: not sure
        else:
            kind = next(iter(kinds), None)
        if kind is None and found[:1] == ["order"] and len(found) > 1:
            kind = "ADD"
        named = {_name_word(w) for w in found
                 if w not in _MARKERS and w not in _FILLERS and _name_word(w) not in _FILLERS and not w.isdecimal()}
        whole = "ALL" in found or (kind == "REMOVE" and bool({"cart", "basket", "कार्ट"} & set(found)))
        if kind or named or whole or any(w.isdecimal() or w in _NUMBERS for w in found):
            out.append(Clause(kind, named, whole, f" {' '.join(found)} "))
    return out, " EXCEPT " in marked


def _inherit(clauses: list[Clause], default: str | None) -> None:
    """A clause with no command follows the one before it, else the one after it:
    "remove the dosa and the vada", "dosa aur vada hata do"."""
    commands = [c.kind for c in clauses]
    for i, clause in enumerate(clauses):
        if clause.kind is None and clause.named and _FINE.search(clause.raw):
            clause.kind = "KEEP"  # "biryani theek hai, paneer hata do"
        elif clause.kind is None:
            before = next((k for k in reversed(commands[:i]) if k), None)
            clause.kind = before or next((k for k in commands[i:] if k), None) or default


def _matches(named: set[str], cart: list[str]) -> set[int]:
    """Dishes whose name has every named word. An exact name wins: "masala dosa" is not "Mysore Masala Dosa"."""
    found = set()
    for i, dish in enumerate(cart):
        parts = _name_words(dish)
        if all(w in parts or (len(w) >= 5 and difflib.get_close_matches(w, parts, 1, 0.8)) for w in named):
            found.add(i)
    exact = {i for i in found if _name_words(base_name(cart[i])) == named}
    return exact or found


def _in_text(text: str, cart: list[str]) -> set[int]:
    """Dishes that the text names in full. The size counts only if two dishes share the name."""
    said = _name_words(text)
    found = {i for i, dish in enumerate(cart) if _name_words(base_name(dish)) <= said}
    base = {i: _name_words(base_name(cart[i])) for i in found}
    found = {i for i in found if not any(base[i] < base[j] for j in found)}
    twins = {i for i in found if any(i != j and base[i] == base[j] for j in found)}
    sized = {i for i in twins if _name_words(cart[i]) <= said and _name_words(cart[i]) != base[i]}
    return (found - twins) | (sized if len(sized) == 1 else set())


def _it(cart: list[str], last_reply: str) -> set[int]:
    """What "it" means: the only dish in the cart, or the only cart dish in Genie's last reply."""
    if len(cart) == 1:
        return {0}
    found = _in_text(last_reply, cart)
    return found if len(found) == 1 else set()


def _question(last_reply: str) -> str:
    asked = re.findall(r"[^.!?।\n]*\?", last_reply)
    return asked[-1] if asked else ""


def _has_number(clause: Clause) -> bool:
    return any(w.isdecimal() or w in _NUMBERS for w in clause.raw.split())


def _unclear(clause: Clause) -> bool:
    """A command that names no dish and may be about something else."""
    return not clause.named and (" BARE " in clause.raw or _ORDER.search(clause.raw) is not None)


def _earlier_swap(previous: str, cart: list[str]) -> set[int]:
    """"swap the paneer for something milder" - "Dal Makhani or Veg Thali?" - "the dal": the paneer may go."""
    allowed: set[int] = set()
    for clause in _clauses(previous)[0]:
        if clause.kind == "SWAP" and not _unclear(clause):
            found = _matches(clause.named, cart) if clause.named else _it(cart, "")
            allowed |= found if len(found) == 1 else set()
    return allowed


def _agreed(question: str, cart: list[str], last_reply: str, reduce: bool) -> set[int]:
    """What a plain "yes" allows: only what Genie's own question proposed to remove."""
    if _ALTERNATIVE.search(_tokens(question)):
        return set()  # "remove it or place the order?": yes to what?
    allowed: set[int] = set()
    for clause in _clauses(question)[0]:
        lower = reduce and (clause.kind == "LESS" or (_has_number(clause) and _CHANGE_QTY.search(clause.raw)))
        if (clause.kind in ("REMOVE", "SWAP") or lower) and not _unclear(clause):
            if clause.whole:
                return set(range(len(cart)))
            allowed |= _in_text(clause.raw, cart) or (_it(cart, last_reply) if not clause.named else set())
    return allowed


def removable(message: str, cart: list[str], *, last_reply: str = "", previous: str = "",
              reduce: bool = False) -> set[int]:
    """Positions of the cart dishes that the user clearly asked to remove. Empty when in doubt.

    cart: dish names. last_reply: Genie's last text. previous: the user's message before this one.
    reduce=True also accepts a request for a lower quantity ("make it one", "biryani kam karo").
    """
    question = _question(last_reply)
    if is_clear_yes(message):
        return _agreed(question, cart, last_reply, reduce) | _earlier_swap(previous, cart)
    if _SHOULD_I.search(_tokens(message)) or len(_tokens(message).split()) > MAX_WORDS:
        return set()
    everything = set(range(len(cart)))
    clauses, exception = _clauses(message)
    commands = {c.kind for c in clauses}
    keep_only = "KEEP" in commands and "REMOVE" not in commands and _ONLY.search(_tokens(message))
    if exception and not (commands == {"REMOVE"} and any(c.whole for c in clauses)):
        return set()  # an exception to something else than "remove everything"
    if exception or keep_only:  # "remove everything except the dosa", "keep only the dosa"
        kept = [_matches(c.named, cart) for c in clauses if c.named]
        return everything - set().union(*kept) if kept and all(kept) else set()

    asked = {c.kind for c in _clauses(question)[0]} & {"REMOVE", "SWAP"}
    _inherit(clauses, "REMOVE" if asked else None)  # "which one should I remove?" - "the dosa"
    if reduce:
        for clause in clauses:
            if clause.kind in (None, "LESS"):  # None here means a clause with a number or a dish
                clause.kind = "REMOVE" if clause.kind == "LESS" or _has_number(clause) else None

    kept = [_matches(c.named, cart) if c.named else set() for c in clauses if c.kind == "KEEP"]
    if not all(kept):
        return set()  # "don't remove it", or something to keep that is not in the cart
    allowed: set[int] = set()
    targets = [c for c in clauses if c.kind in ("REMOVE", "SWAP") and not _unclear(c)]
    for clause in targets:
        if clause.named:
            found = _matches(clause.named, cart)
            if len(found) == 1 or clause.whole:  # two dosas and "remove the dosa": ask which one
                allowed |= found
        elif clause.whole:
            allowed |= everything if len(cart) == 2 or not _BOTH.search(_tokens(message)) else set()
        elif not any(c.named for c in clauses if c.kind != "ADD"):  # "it" may mean another named thing
            allowed |= _it(cart, last_reply)
    if not targets and "KEEP" not in commands and previous and not _REFUSAL.search(_tokens(message)):
        allowed |= _earlier_swap(previous, cart)
    return allowed - set().union(*kept)
