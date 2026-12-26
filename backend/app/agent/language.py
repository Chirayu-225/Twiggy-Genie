"""The language of Genie's next reply, read from the user's words. Pure functions: no database and no HTTP.

Dish names prove nothing: "add paneer and jeera rice" is English. Only words that are not in a dish name count.
A message that proves nothing (a short yes or no, or only a dish name) keeps the language of the message before it.
"""

import re
import unicodedata
from collections.abc import Iterable

from app.agent.checks import is_clear_yes

ENGLISH, HINGLISH, HINDI = "English", "Hinglish", "Hindi"

# Hindi words in Latin letters. One is enough. Words that are also English ("do", "main", "me", "to", "hi", "teen")
# and food words are left out on purpose.
_HINGLISH_WORDS = set("""
hai hain hoon tha thi hoga hogi ho hua hui raha rahi rahe
mujhe mujhko mujhse mera meri mere hum hume humein humko hamara aap aapka aapki aapke aapko tum tumhara tumhe tu
yeh ye woh wo isko ise iska iski usko unko inko
kya kyu kyun kyon kaise kaisa kaisi kahan kab kaun kitna kitne kitni konsa kaunsa kaunsi
ka ki ke ko se mein mai aur ya lekin magar bhi sirf bas toh tak wala wali wale vala vali vale liye saath
nahi nahin nhi nai mat bina haan haa haanji ji
kar karo kare karna karke karde kardo karein kariye karta karti krdo kr dijiye dijie dena dedo dega degi doon dikhao dikha
batao bata bolo chahiye chahie chaiye chahta chahti mangwa mangwao mangwado manga mangao mangado bhejo bhej lao laana lana
hata hatao hatado hatana nikal nikalo badal badlo badalo dalo daalo daal rakho rakh laga lagao lagado khali khaali saaf
khana khaana khane khaane khao khilao kha peena
kuch koi kuchh sab sabhi sabse saara sara poora pura dono thoda thodi zyada jyada kam accha acha achha achhi theek thik sahi
abhi aaj kal jaldi phir pehle pahle baad andar bahar wahi yahi waisa aisa pichla pichli
ek paanch panch chhe saat aath nau das sau hazaar hazar dhai dedh aadha adha aadhe ghanta ghante
teekha tikha teekhi meetha mitha namkeen sasta sasti saste mehnga thanda
bhai bhaiya yaar arre chalo chalega milega milegi kijiye kijie shukriya dhanyavaad namaste
""".split())

# Common English words of a food chat. Without this list, an unknown Hinglish spelling would count as English.
_ENGLISH_WORDS = set("""
a an the this that these those my your our it its i im ive you we they he she me us them
is are was were be been am have has had does did can could will would shall should may might must
and or but if because then than so not dont doesnt didnt cant wont isnt without with from for of on in at by to into about
under over below above within between before after around near more less most least
what which who when where why how there here
add order want need like love give get show find search make take put bring send buy place confirm cancel clear remove delete
empty change replace swap switch keep leave track check tell help start stop try repeat eat deliver choose pick recommend suggest
cart dish dishes food meal lunch dinner breakfast snack dessert drink restaurant restaurants menu price total budget delivery
one two three four five six another other some any something anything everything nothing all both each only just also too
new last same usual next first second instead again now today tonight later please hello hey thanks thank great good nice best
spicy mild sweet hot cold cheap cheaper cheapest fast fastest quick light heavy fresh free vegetarian vegan allergic allergy
minutes minute hour rupees people person hungry time address profile open closed yes no
""".split())

# A reply that agrees or refuses and says nothing else, and the text of the button on the preview card.
_SHORT_NO = {"no", "nope", "nah", "no thanks", "no thank you", "nahi", "nahin", "nhi", "nai", "mat karo", "ji nahi",
             "नहीं", "नही", "जी नहीं", "मत करो"}
_BUTTON = "yes i confirm the total"
_DEVANAGARI = re.compile(r"[\u0904-\u0939\u0958-\u0961\u0972-\u097f]")


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"['’\u093c\u200c\u200d]", "", text)
    return " ".join("".join(c if unicodedata.category(c)[0] in "LM" else " " for c in text).split())


def message_language(message: str, dish_words: set[str]) -> str | None:
    """English, Hinglish or Hindi, or None if the message does not show it."""
    text = _plain(message)
    short_yes = len(text.split()) <= 2 and is_clear_yes(re.sub(r"\d[\d,]*", "", message))
    if short_yes or text in _SHORT_NO or text == _BUTTON:
        return None
    if _DEVANAGARI.search(text):
        return HINDI
    words = set(re.sub(r"\b(?:chow|lo) mein\b", " ", text).split()) - dish_words  # "mein" is also Hindi for "in"
    if words & _HINGLISH_WORDS:
        return HINGLISH
    return ENGLISH if words & _ENGLISH_WORDS else None


def reply_language(messages: list[str], dish_names: Iterable[str] = ()) -> str:
    """The language of the latest user message that shows one. English if none does."""
    dish_words = set(_plain(" ".join(dish_names)).split())
    return next((found for m in reversed(messages) if (found := message_language(m, dish_words))), ENGLISH)


_FORM = {
    ENGLISH: "English. Use no Hindi or Hinglish words except dish and restaurant names",
    HINGLISH: "Hinglish: Hindi in Latin letters, not in Devanagari",
    HINDI: "Hindi in Devanagari script. Dish and restaurant names can stay in Latin letters",
}


def language_instruction(language: str) -> str:
    return (f"\n\nReply language for this turn, found by the app: {_FORM[language]}. "
            "Follow this even if earlier messages used another language.")
