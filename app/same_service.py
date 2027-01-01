"""Asks a customer who already has an upcoming booking for the same work: add another one, or move it?

Like address_check.py: asked by code, and nothing is booked or moved before the answer.
record["service_check"] = {id, status, jobs: the job IDs shown, booking: the book_job arguments, text, at}
"""
import json
import re
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import bookings, config, language

_TZ = ZoneInfo(config.TIMEZONE)

ASKED, ADD = "asked", "add"  # ADD is also an answer. The other answer is the job ID to move
MOVE = "move"
VALID_FOR = timedelta(days=1)
_TAP = "svc"  # button data: "svc:add:<id>" or "svc:JOB-4E094E:<id>"
MAX_SHOWN = 3

TEXTS = {
    language.ENGLISH: {
        "ask": "You already have a booking for this work:\n{jobs}\n\nShould I add another one on {when}, or move the old one to that time?",
        ADD: "Add another", MOVE: "Move it", "move_one": "Move {job_id}",
        "taken": "That time is not free any more, so I changed nothing. Which other day or time suits you?",
    },
    language.TANGLISH: {
        "ask": "Indha velaikku munnadiye booking irukku:\n{jobs}\n\n{when}-ku innoru booking podava, illa pazhaya booking-a andha "
               "nerathukku maathava?",
        ADD: "Innoru booking", MOVE: "Maathunga", "move_one": "{job_id} maathunga",
        "taken": "Andha neram ippo free-a illa, so edhuvum maathala. Vera endha naal illa neram venum?",
    },
    language.TAMIL: {
        "ask": "இந்த வேலைக்கு ஏற்கனவே புக்கிங் உள்ளது:\n{jobs}\n\n{when} நேரத்திற்கு இன்னொரு புக்கிங் சேர்க்கவா, அல்லது பழைய புக்கிங்கை "
               "அந்த நேரத்திற்கு மாற்றவா?",
        ADD: "இன்னொன்று சேர்", MOVE: "மாற்று", "move_one": "{job_id} மாற்று",
        "taken": "அந்த நேரம் இப்போது காலியாக இல்லை, அதனால் எதையும் மாற்றவில்லை. வேறு எந்த நாள் அல்லது நேரம் வேண்டும்?",
    },
    language.HINDI: {
        "ask": "इस काम के लिए आपकी बुकिंग पहले से है:\n{jobs}\n\n{when} के लिए एक और बुकिंग जोड़ूँ, या पुरानी बुकिंग को उस समय पर कर दूँ?",
        ADD: "एक और जोड़ें", MOVE: "समय बदलें", "move_one": "{job_id} बदलें",
        "taken": "वह समय अब खाली नहीं है, इसलिए मैंने कुछ नहीं बदला। कौन सा दूसरा दिन या समय ठीक रहेगा?",
    },
}

# Typed answers. Only the whole message counts. "yes" is not clear here, so it is not in the list
_TYPED = {
    ADD: {"add", "add one more", "another", "another one", "one more", "new booking", "add it", "innonu", "innonnu", "innoru",
          "innoru booking podunga", "pudhu booking", "aur ek", "ek aur", "இன்னொன்று", "இன்னொரு புக்கிங்", "एक और", "एक और बुकिंग"},
    MOVE: {"move", "move the old one", "move old one", "move that", "change it", "change the time", "reschedule", "maathu", "mathunga",
           "maathunga", "badal do", "மாற்றுங்கள்", "மாத்துங்க", "बदल दो", "बदल दीजिए"},
}
for _texts in TEXTS.values():
    for _answer in (ADD, MOVE):
        _TYPED[_answer].add(_texts[_answer].lower())

# Words that do not say what the work is about, for bookings that were made without items
_GENERAL = set("""
    install installation installing repair replace replacement fitting fix fixing new old labour only work works job charge
    and or the for of in at to with a an point points ceiling tube electrical service x
""".split())


def _words(text: str) -> set[str]:
    return {w.rstrip("s") or w for w in re.findall(r"[a-z]+", text.lower()) if w not in _GENERAL}


def _keys(items: list[dict] | None, card: dict) -> set[str]:
    return {i.get("service_key") for i in items or []} & set(card)


def find(phone: str, service: str, items: list[dict], card: dict) -> list[dict]:
    """The customer's upcoming bookings for the same work, earliest first."""
    keys = _keys(items, card)
    words = _words(" ".join([service, *(card[k]["label"] for k in keys)]))
    found = []
    for event in bookings.upcoming(phone):
        other = _keys(event.get("items"), card)
        if keys & other if keys and other else words & _words(event["service"]):
            found.append(event)
    return found


def current(record: dict) -> dict | None:
    check = record.get("service_check")
    if not check or datetime.fromisoformat(check["at"]) < datetime.now(_TZ) - VALID_FOR:
        return None
    return check


def may_add(record: dict, events: list[dict]) -> bool:
    """The customer saw all these bookings and wants another one."""
    check = current(record)
    return bool(check and check["status"] == ADD and {e["id"] for e in events} <= set(check["jobs"]))


def ask(record: dict, events: list[dict], booking: dict, lang: str) -> dict:
    when = bookings.when(f"{booking['date']}T{booking['start_time']}:00", lang)
    jobs = "\n".join(f"• {e['id']}: {e['service']}, {bookings.when(e['start'], lang)}" for e in events[:MAX_SHOWN])
    record["service_check"] = {"id": uuid.uuid4().hex, "status": ASKED, "jobs": [e["id"] for e in events], "booking": booking,
                               "text": TEXTS[lang]["ask"].format(jobs=jobs, when=when),
                               "at": datetime.now(_TZ).isoformat(timespec="seconds")}
    return record["service_check"]


def typed_answer(record: dict, message: str) -> str | None:
    """ADD or the job ID to move, when the message clearly answers a question that was the last thing the bot said."""
    check, turns = current(record), record.get("turns") or []
    if (not check or check["status"] != ASKED or not turns or turns[-1]["role"] != "assistant"
            or check["text"] not in turns[-1]["text"]):
        return None
    text = " ".join(re.sub(r"[.,!।]", " ", message.lower()).split())
    if text in _TYPED[ADD]:
        return ADD
    return check["jobs"][0] if text in _TYPED[MOVE] and len(check["jobs"]) == 1 else None


def buttons(check: dict, lang: str) -> str:
    texts, jobs = TEXTS[lang], check["jobs"][:MAX_SHOWN]
    rows = [(texts[ADD], ADD)] + [(texts[MOVE] if len(jobs) == 1 else texts["move_one"].format(job_id=j), j) for j in jobs]
    return json.dumps({"inline_keyboard": [[{"text": t, "callback_data": f"{_TAP}:{answer}:{check['id']}"}] for t, answer in rows]})


def parse_tap(query: dict) -> tuple[str, str] | None:
    """(ADD or a job ID, question id), or None for another button."""
    kind, _, rest = (query.get("data") or "").partition(":")
    answer, _, check_id = rest.partition(":")
    return (answer, check_id) if kind == _TAP else None


def memory_line(record: dict) -> str:
    check = current(record)
    if not check or check["status"] != ASKED:
        return ""
    b = check["booking"]
    return (f"NOT BOOKED YET: {b['service']}, {b['date']} {language.clock(b['start_time'])}. The customer was asked whether to add it "
            f"to {', '.join(check['jobs'])} or to move that booking. If they want another one, call book_job again with add_another "
            "true. If they want to move the old one, call reschedule_booking.")
