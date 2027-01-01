"""The buttons on a website booking ticket: "Change time" and "Cancel booking", which asks first.

Only the question is here. What may be changed, and the answers, come from bookings.py, as in the chat.
"""
import json

from . import bookings, language, site

MOVE, CANCEL, YES, NO = "move", "cancel", "yes", "no"
_TAP = "ticket"  # button data: "ticket:cancel:JOB-4E094E". The page itself opens the times for "ticket:move:..."

TEXTS = {
    language.ENGLISH: {"ask": "Do you really want to cancel this booking?\n\n{job}", YES: "Yes, cancel it", NO: "No, keep it",
                       "kept": "Your booking stays as it is:\n\n{job}"},
    language.TANGLISH: {"ask": "Indha booking-a kandippa cancel pannanuma?\n\n{job}", YES: "Aama, cancel pannunga", NO: "Vendaam, irukkattum",
                        "kept": "Unga booking appadiye irukku:\n\n{job}"},
    language.TAMIL: {"ask": "இந்த புக்கிங்கை நிச்சயமாக ரத்து செய்ய வேண்டுமா?\n\n{job}", YES: "ஆம், ரத்து செய்", NO: "வேண்டாம், இருக்கட்டும்",
                     "kept": "உங்கள் புக்கிங் அப்படியே உள்ளது:\n\n{job}"},
    language.HINDI: {"ask": "क्या आप सच में यह बुकिंग रद्द करना चाहते हैं?\n\n{job}", YES: "हाँ, रद्द कीजिए", NO: "नहीं, रहने दीजिए",
                     "kept": "आपकी बुकिंग वैसी ही है:\n\n{job}"},
}


def _keyboard(job_id: str, labels: dict) -> str:
    return json.dumps({"inline_keyboard": [[{"text": text, "callback_data": f"{_TAP}:{action}:{job_id}"} for action, text in labels.items()]]})


def buttons(job_id: str, lang: str) -> str:
    return _keyboard(job_id, {MOVE: site.TEXTS[lang]["move"], CANCEL: site.TEXTS[lang]["cancel"]})


def parse_tap(query: dict) -> tuple[str, str] | None:
    """(CANCEL, YES or NO, job ID)"""
    kind, _, rest = (query.get("data") or "").partition(":")
    action, _, job_id = rest.partition(":")
    return (action, job_id) if kind == _TAP and action in (CANCEL, YES, NO) else None


def question(event: dict, answer: str, lang: str) -> tuple[str, str]:
    """Returns (text, buttons): the question before cancelling, or after NO the ticket's buttons again."""
    text = TEXTS[lang]["ask" if answer == CANCEL else "kept"].format(job=bookings.line(event, lang))
    return text, (_keyboard(event["id"], {a: TEXTS[lang][a] for a in (YES, NO)}) if answer == CANCEL else buttons(event["id"], lang))
