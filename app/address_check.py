"""Asks a returning customer where the work is, before a new booking is made.

The question, the wait for an answer and the booking are done by code (tools.py), never left to the AI model.
record["address_check"] = {id, status, address, booking: the book_job arguments without the address, at}
"""
import difflib
import json
import re
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import bookings, config, language

_TZ = ZoneInfo(config.TIMEZONE)

ASKED, CONFIRMED, DIFFERENT = "asked", "confirmed", "different"
VALID_FOR = timedelta(days=1)  # after that the address is asked again
_TAP = "addr"  # button data: "addr:same:<id>"
SAME, OTHER = "same", "other"

TEXTS = {
    language.ENGLISH: {
        "ask": "Is the work at {address}, or at a different location?",
        SAME: "Same address", OTHER: "Different address",
        "new": "Please send the address where the work is.",
        "taken": "That time is not free any more, so nothing is booked yet. Which other day or time suits you?",
        "old": "This question is already closed.",
    },
    language.TANGLISH: {
        "ask": "Velai {address}-la dhaana, illa vera edathulaya?",
        SAME: "Adhe address", OTHER: "Vera address",
        "new": "Velai nadakka vendiya address-a anuppunga.",
        "taken": "Andha neram ippo free-a illa, so innum book aagala. Vera endha naal illa neram venum?",
        "old": "Indha kelvi mudinjiduchu.",
    },
    language.TAMIL: {
        "ask": "வேலை {address} என்ற முகவரியிலா, அல்லது வேறு இடத்திலா?",
        SAME: "அதே முகவரி", OTHER: "வேறு முகவரி",
        "new": "வேலை நடக்க வேண்டிய முகவரியை அனுப்புங்கள்.",
        "taken": "அந்த நேரம் இப்போது காலியாக இல்லை, அதனால் இன்னும் புக் ஆகவில்லை. வேறு எந்த நாள் அல்லது நேரம் வேண்டும்?",
        "old": "இந்தக் கேள்வி முடிந்துவிட்டது.",
    },
    language.HINDI: {
        "ask": "काम {address} पर है, या किसी दूसरी जगह?",
        SAME: "वही पता", OTHER: "दूसरा पता",
        "new": "जहाँ काम है, वहाँ का पता भेजिए।",
        "taken": "वह समय अब खाली नहीं है, इसलिए अभी बुकिंग नहीं हुई है। कौन सा दूसरा दिन या समय ठीक रहेगा?",
        "old": "यह सवाल बंद हो चुका है।",
    },
}

# Typed answers: WhatsApp has no buttons, and on Telegram people also type. Only the whole message counts
_TYPED = {
    SAME: {"same", "yes", "yes same", "yes same address", "same place", "same location", "same address than", "same address thaan",
           "same than", "aama", "ama", "aama adhe address", "adhe", "athe address", "haan", "haan wahi", "wahi", "wahi pata",
           "அதே", "ஆமா", "ஆம்", "ஆமாம்", "அதே இடம்", "हाँ", "हां", "जी हाँ", "वही", "हाँ वही"},
    OTHER: {"different", "no", "no different", "different location", "different place", "other address", "another address",
            "new address", "vera", "vera edam", "illa", "illai", "illa vera address", "nahi", "nahin", "doosra pata", "alag",
            "வேறு", "வேற", "வேறு இடம்", "இல்லை", "இல்ல", "नहीं", "दूसरा", "अलग पता", "दूसरी जगह"},
}
for _texts in TEXTS.values():
    for _answer in (SAME, OTHER):
        _TYPED[_answer].add(_texts[_answer].lower())


def _plain(address: str) -> str:
    return "".join(c for c in (address or "").lower() if not re.match(r"[\s\W_]", c) or "\u0900" <= c <= "\u0bff")


def tidy(address: str) -> str:
    """'12 Gandhi Street , Adyar' -> '12 Gandhi Street, Adyar'"""
    return re.sub(r"\s+,", ",", " ".join(address.split()))


def equal(a: str, b: str) -> bool:
    return _plain(a) == _plain(b)


def similar(a: str, b: str) -> bool:
    """Perhaps the same address, written in another way. When in doubt the customer is asked again."""
    a, b = _plain(a), _plain(b)
    return not a or a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() > 0.8


def current(record: dict) -> dict | None:
    check = record.get("address_check")
    if not check or datetime.fromisoformat(check["at"]) < datetime.now(_TZ) - VALID_FOR:
        return None
    return check


def ask(record: dict, address: str, booking: dict) -> dict:
    """Remember the booking that waits for the customer's answer."""
    record["address_check"] = {"id": uuid.uuid4().hex, "status": ASKED, "address": address, "booking": booking,
                               "at": datetime.now(_TZ).isoformat(timespec="seconds")}
    return record["address_check"]


def question(check: dict, lang: str) -> str:
    """With the price, so the customer always sees it before the booking is made."""
    price = bookings.price_text(check["booking"].get("quote"), lang)
    return f"{price}\n\n" * bool(price) + TEXTS[lang]["ask"].format(address=check["address"])


def typed_answer(record: dict, message: str) -> str | None:
    """SAME or OTHER, when the message clearly answers a question that was the last thing the bot said."""
    check, turns = current(record), record.get("turns") or []
    if not check or check["status"] != ASKED or not turns or turns[-1]["role"] != "assistant":
        return None
    if not any(question(check, lang) in turns[-1]["text"] for lang in language.ALL):
        return None
    text = " ".join(re.sub(r"[.,!।]", " ", message.lower()).split())
    return next((answer for answer, words in _TYPED.items() if text in words), None)


def buttons(check: dict, lang: str) -> str:
    return json.dumps({"inline_keyboard": [[
        {"text": TEXTS[lang][answer], "callback_data": f"{_TAP}:{answer}:{check['id']}"} for answer in (SAME, OTHER)]]})


def parse_tap(query: dict) -> tuple[str, str] | None:
    """(SAME or OTHER, question id), or None for another button."""
    kind, _, rest = (query.get("data") or "").partition(":")
    answer, _, check_id = rest.partition(":")
    return (answer, check_id) if kind == _TAP and answer in (SAME, OTHER) else None


def memory_line(record: dict) -> str:
    """What the AI model must know about a booking that is not made yet."""
    check = current(record)
    if not check:
        return ""
    b = check["booking"]
    job = f"{b['service']}, {b['date']} {language.clock(b['start_time'])}, duration_hours {b['duration_hours']}"
    if check["status"] == CONFIRMED:
        return f"Address confirmed for the next booking: {check['address']}. Not booked yet, the time was taken: {job}"
    if check["status"] == DIFFERENT:
        return (f"NOT BOOKED YET: {job}. The customer said the work is not at {check['address']}. As soon as they give the new "
                "address, call book_job with it. Until then ask for the address.")
    return (f"NOT BOOKED YET: {job}. The customer was asked if the work is at {check['address']}. If they now give another "
            "address, call book_job with that one. If they say it is the same, call book_job with the same one.")
