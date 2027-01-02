"""The language of a customer: the one they chose with /start or /language, otherwise the one they write in."""
import re
from datetime import date, datetime

from . import workers

TAMIL, ENGLISH, TANGLISH, HINDI = "tamil", "english", "tanglish", "hindi"
ALL = (ENGLISH, TAMIL, TANGLISH, HINDI)

_TAMIL_SCRIPT = re.compile(r"[\u0B80-\u0BFF]")
_HINDI_SCRIPT = re.compile(r"[\u0900-\u097F]")
_WORDS = re.compile(r"[a-z]+")
# Common Tamil words in English letters. Words that are also English ("in", "man", "call") are left out.
_TANGLISH_WORDS = set("""
    vanakkam naan naa unga ungal enga engal enna ena epdi eppadi eppo epo evlo evalo yaar yen
    naalaiku nalaiku naalaikku nalaikku naalai nalai innaiku inniku innaikku indru ippo ipo apram appuram
    kaalai kaalaila kalaila maalai malai saayangalam manikku maniku mani neram naal
    venum vendum vendam venam venum irukku iruku irukka iruka irundhuchu illa illai aama ama seri sari
    panna pannanum pannunga pannuga pannalam panni mudiyuma mudiyum mudiyala mudiyathu mudiyadhu
    varanum varuma varuveengala varamudiyuma vaanga vanga varalam vara poga aagum agum aaguma
    sollunga solunga sollu kudunga thaan dhaan romba konjam velai veetla veedu veettuku
    indha intha andha antha adhu idhu athu ithu nandri anna akka oru rendu moonu naalu
""".split())
# Two of these are enough for a short English message: "Show my bookings"
_ENGLISH_WORDS = set("my what show are is have any all please the do when".split())
# Hindi in English letters. "hai" is left out: many people write "Hai" for "Hi"
_HINDI_WORDS = set("""
    namaste kya kyaa nahi nahin chahiye mera meri mujhe aap aapka kitna kitne kitni kab karna karo kijiye lagana lagwana
    theek thik hoon kripya
""".split())


_TA_DAYS = ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"]
_TA_MONTHS = ["ஜனவரி", "பிப்ரவரி", "மார்ச்", "ஏப்ரல்", "மே", "ஜூன்", "ஜூலை", "ஆகஸ்ட்", "செப்டம்பர்", "அக்டோபர்",
              "நவம்பர்", "டிசம்பர்"]
_HI_DAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
_HI_MONTHS = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
_DAY_NAMES = {TAMIL: (_TA_DAYS, _TA_MONTHS), HINDI: (_HI_DAYS, _HI_MONTHS)}


def day_text(day: date, lang: str = ENGLISH) -> str:
    """'Tuesday 5 January', or '5 ஜனவரி (செவ்வாய்)'"""
    if lang in _DAY_NAMES:
        days, months = _DAY_NAMES[lang]
        return f"{day.day} {months[day.month - 1]} ({days[day.weekday()]})"
    return f"{day:%A} {day.day} {day:%B}"


def clock(hm: str) -> str:
    """'09:00' -> '9:00 AM'"""
    return datetime.strptime(hm, "%H:%M").strftime("%I:%M %p").lstrip("0")


def clock24(text: str) -> str:
    """'9:00 AM', '9 am' or '09:00' -> '09:00'. Anything else is returned as it is."""
    plain = str(text).upper().replace(".", "").replace(" ", "")
    for form in ("%I:%M%p", "%I%p", "%H:%M"):
        try:
            return datetime.strptime(plain, form).strftime("%H:%M")
        except ValueError:
            pass
    return text


_TIME = re.compile(r"(?<![\d:])(\d{1,2}):([0-5]\d)(?![\d:])(?!\s*[ap]\.?\s?m\b)", re.IGNORECASE)


def am_pm(text: str) -> str:
    """Times like 09:00 and 15:00 in a reply of the AI model -> 9:00 AM and 3:00 PM.
    1:00 to 8:00 stay as they are: '3:00' may mean the afternoon, and a guess could be wrong."""
    def change(m):
        return clock(f"{int(m[1]):02}:{m[2]}") if 9 <= int(m[1]) <= 23 else m[0]
    return _TIME.sub(change, text)


def detect(text: str) -> str | None:
    """The language of one message, or None when it does not show one (e.g. 'ok', '11 AM', an address)."""
    if _TAMIL_SCRIPT.search(text):
        return TAMIL
    if _HINDI_SCRIPT.search(text):
        return HINDI
    words = _WORDS.findall(text.lower())
    enough = 1 if workers.in_india() else 2  # elsewhere one such word is often Italian or Spanish: "mani", "seri", "para"
    if len(_TANGLISH_WORDS.intersection(words)) >= enough:
        return TANGLISH
    if len(_HINDI_WORDS.intersection(words)) >= enough:
        return HINDI
    return ENGLISH if len(words) >= 4 or len(_ENGLISH_WORDS.intersection(words)) >= 2 else None


def is_english(text: str) -> bool:
    """Surely, and not Spanish or another language that detect() does not know."""
    return text.isascii() and detect(text) == ENGLISH and len(_ENGLISH_WORDS.intersection(_WORDS.findall(text.lower()))) >= 2


def chosen(record: dict | None) -> str | None:
    """The language the customer picked with the buttons, or None."""
    lang = (record or {}).get("language")
    return lang if lang in ALL else None


def of_customer(record: dict | None, message: str = "") -> str:
    """The chosen language, or else that of the newest message that shows one. message: one that is not saved yet."""
    found = chosen(record) or detect(message)
    if found:
        return found
    for turn in reversed((record or {}).get("turns", [])):
        if turn["role"] == "user":
            found = detect(turn["text"])
            if found:
                return found
    return TANGLISH if workers.in_india() else ENGLISH
