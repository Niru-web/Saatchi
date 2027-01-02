"""A customer gives a mobile number before the first booking, so that the worker can call. WhatsApp shows it by itself.
On the website there is a form for name and number. On Telegram a button under the chat sends the number, or it is typed.

Asked and checked by code. The number is never used to find a customer, and it is kept out of the chat history that the
AI model reads. record["contact"] = {phone, verified, at}, record["contact_check"] = {id, name, phone, booking, address, at}
"""
import json
import re
import unicodedata
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import bookings, channels, config, language

_TZ = ZoneInfo(config.TIMEZONE)
VALID_FOR = timedelta(days=1)  # so long the booking waits
_TAP = "tel"  # button data: "tel:yes:<id>"
YES, NO = "yes", "no"
ASKED = (channels.WEB, channels.TELEGRAM)

TEXTS = {
    language.ENGLISH: {
        "need": "To book {when}, please give your name and mobile number in the form below, so that {worker} can reach you. Nothing is booked yet.",
        "ask": "{name}, is {phone} your correct mobile number?", YES: "Yes, correct", NO: "No, change it",
        "need_telegram": "To book {when}, please send your mobile number with the button below, or type it here, so that {worker} can call you. Nothing is booked yet.", "call_telegram": "Please send your mobile number with the button below, or type it here, so that {worker} can call you.",
        "share": "📱 Send my number", "call": "Please give your name and mobile number in the form below, so that {worker} can call you.", "again": "Please enter the number again.", "saved": "Thank you, your number is saved.",
        "bad_phone": "Please enter a 10-digit Indian mobile number.", "bad_name": "Please enter your name.",
    },
    language.TANGLISH: {
        "need": "{when}-ku book panna, keezha irukka form-la unga peyar and mobile number kudunga. Appo dhaan {worker} ungala contact panna mudiyum. Innum book aagala.",
        "ask": "{name}, {phone} unga sariyana mobile number dhaana?", YES: "Aama, sari", NO: "Illa, maathanum",
        "need_telegram": "{when}-ku book panna, keezha irukka button-a tap panni unga mobile number anuppunga, illa inga type pannunga. Appo dhaan {worker} ungala koopida mudiyum. Innum book aagala.", "call_telegram": "Keezha irukka button-a tap panni unga mobile number anuppunga, illa inga type pannunga, appo {worker} ungala koopida mudiyum.",
        "share": "📱 En number anuppu", "call": "Keezha irukka form-la unga peyar and mobile number kudunga, appo {worker} ungala koopida mudiyum.", "again": "Number-a thirumba type pannunga.", "saved": "Nandri, unga number save aagiduchu.",
        "bad_phone": "10 digit Indian mobile number kudunga.", "bad_name": "Unga peyar kudunga.",
    },
    language.TAMIL: {
        "need": "{when} நேரத்திற்கு புக் செய்ய, கீழே உள்ள படிவத்தில் உங்கள் பெயரையும் மொபைல் எண்ணையும் கொடுங்கள். அப்போதுதான் {worker} உங்களைத் தொடர்பு கொள்ள முடியும். இன்னும் புக் ஆகவில்லை.",
        "ask": "{name}, {phone} உங்கள் சரியான மொபைல் எண்ணா?", YES: "ஆம், சரி", NO: "இல்லை, மாற்று",
        "need_telegram": "{when} நேரத்திற்கு புக் செய்ய, கீழே உள்ள பட்டனைத் தட்டி உங்கள் மொபைல் எண்ணை அனுப்புங்கள், அல்லது இங்கே எழுதுங்கள். அப்போதுதான் {worker} உங்களை அழைக்க முடியும். இன்னும் புக் ஆகவில்லை.", "call_telegram": "{worker} உங்களை அழைக்க, கீழே உள்ள பட்டனைத் தட்டி உங்கள் மொபைல் எண்ணை அனுப்புங்கள், அல்லது இங்கே எழுதுங்கள்.",
        "share": "📱 என் எண்ணை அனுப்பு", "call": "{worker} உங்களை அழைக்க, கீழே உள்ள படிவத்தில் உங்கள் பெயரையும் மொபைல் எண்ணையும் கொடுங்கள்.", "again": "எண்ணை மீண்டும் உள்ளிடுங்கள்.", "saved": "நன்றி, உங்கள் எண் சேமிக்கப்பட்டது.",
        "bad_phone": "10 இலக்க இந்திய மொபைல் எண்ணை உள்ளிடுங்கள்.", "bad_name": "உங்கள் பெயரை உள்ளிடுங்கள்.",
    },
    language.HINDI: {
        "need": "{when} के लिए बुक करने को नीचे के फ़ॉर्म में अपना नाम और मोबाइल नंबर दीजिए, ताकि {worker} आपसे संपर्क कर सकें। अभी बुकिंग नहीं हुई है।",
        "ask": "{name}, क्या {phone} आपका सही मोबाइल नंबर है?", YES: "हाँ, सही है", NO: "नहीं, बदलना है",
        "need_telegram": "{when} के लिए बुक करने को नीचे के बटन से अपना मोबाइल नंबर भेजिए, या यहाँ लिखिए, ताकि {worker} आपको कॉल कर सकें। अभी बुकिंग नहीं हुई है।", "call_telegram": "नीचे के बटन से अपना मोबाइल नंबर भेजिए, या यहाँ लिखिए, ताकि {worker} आपको कॉल कर सकें।",
        "share": "📱 मेरा नंबर भेजिए", "call": "नीचे के फ़ॉर्म में अपना नाम और मोबाइल नंबर दीजिए, ताकि {worker} आपको कॉल कर सकें।", "again": "नंबर फिर से डालिए।", "saved": "धन्यवाद, आपका नंबर सेव हो गया।",
        "bad_phone": "10 अंकों का भारतीय मोबाइल नंबर डालिए।", "bad_name": "अपना नाम डालिए।",
    },
}


def mobile(raw: str) -> str | None:
    """'98765 43210', '098765-43210' or '+91 98765 43210' -> '+919876543210'. None when it is no Indian mobile number."""
    text = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in raw)
    m = re.fullmatch(r"(?:\+?91|0)?([6-9]\d{9})", re.sub(r"[\s()-]", "", text))
    return f"+91{m[1]}" if m else None


def clean_name(raw: str) -> str:
    """One line, so a name can never look like another line of the worker's alert. '' when there is no letter in it."""
    name = " ".join("".join(c if c.isprintable() else " " for c in raw).split())[:60]
    return name if any(c.isalpha() for c in name) else ""


def spaced(phone: str) -> str:
    return f"+91 {phone[3:8]} {phone[8:]}" if re.fullmatch(r"\+91\d{10}", phone) else phone


def shared(raw: str) -> str | None:
    """The number of a Telegram contact, which can be from any country."""
    digits = re.sub(r"\D", "", raw)
    return mobile(raw) or (f"+{digits}" if 8 <= len(digits) <= 15 else None)


def typed(record: dict, message: str) -> str | None:
    """A mobile number in a Telegram message, when the customer was asked for it. The AI model never gets such a message."""
    if channels.of(record["_id"]) != channels.TELEGRAM or not needed(record) or not current(record):
        return None
    found = re.search(r"(?<![\d+])(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)", message)
    return mobile(found[0]) if found and len(message) - len(found[0]) <= 40 else None


def keyboard(lang: str) -> str:
    """The button of Telegram that sends the customer's own number."""
    return json.dumps({"keyboard": [[{"text": TEXTS[lang]["share"], "request_contact": True}]], "resize_keyboard": True, "one_time_keyboard": True})


NO_KEYBOARD = json.dumps({"remove_keyboard": True})


def _words(record: dict, kind: str, lang: str) -> str:
    return TEXTS[lang][f"{kind}_telegram" if channels.of(record["_id"]) == channels.TELEGRAM else kind]


def call_text(record: dict, lang: str, worker_name: str) -> str:
    return _words(record, "call", lang).format(worker=worker_name)


def whatsapp_number(customer_id: str) -> str:
    """'' when WhatsApp did not show the number."""
    number = customer_id.partition(":")[2]
    return (spaced(number) if re.fullmatch(r"\+91\d{10}", number) else number) if number.startswith("+") else ""


def needed(record: dict) -> bool:
    return channels.of(record["_id"]) in ASKED and not record.get("contact")


def worker_line(record: dict | None) -> str:
    """For the worker's messages, '' without a number."""
    customer_id = (record or {}).get("_id") or ""
    if channels.of(customer_id) == channels.WHATSAPP:
        return f"Phone: {whatsapp_number(customer_id) or 'WhatsApp number-a kaamikkala'} (WhatsApp)"
    contact = (record or {}).get("contact")
    where = "website" if channels.of(customer_id) == channels.WEB else "Telegram"
    return f"Phone: {spaced(contact['phone'])} ({where}{'' if contact.get('verified') else ', not verified'})" if contact else ""


def _start(record: dict, **values) -> dict:
    record["contact_check"] = {"id": uuid.uuid4().hex, "at": datetime.now(_TZ).isoformat(timespec="seconds"), **values}
    return record["contact_check"]


def expect(record: dict) -> None:
    """The customer is asked for a number without a booking."""
    if channels.of(record["_id"]) == channels.TELEGRAM and not current(record):
        _start(record)


def give(record: dict, name: str, phone: str, verified: bool) -> None:
    """A number from Telegram, where nothing has to be confirmed. verified: Telegram says that it is theirs."""
    old = current(record) or {}
    _start(record, name=name, phone=phone, verified=verified, **{k: old[k] for k in ("booking", "address") if k in old})


def current(record: dict) -> dict | None:
    check = record.get("contact_check")
    return check if check and datetime.fromisoformat(check["at"]) > datetime.now(_TZ) - VALID_FOR else None


def wait(record: dict, booking: dict, address: str, lang: str, worker_name: str) -> str:
    """Remember the booking until the customer gave a number. Shows the price, so they always see it before booking."""
    _start(record, booking=booking, address=address)
    price = bookings.price_text(booking.get("quote"), lang)
    when = bookings.when(f"{booking['date']}T{booking['start_time']}", lang)
    return f"{price}\n\n" * bool(price) + _words(record, "need", lang).format(when=when, worker=worker_name)


def ask(record: dict, name: str, phone: str, lang: str) -> tuple[str, str]:
    """Show the number back. Returns (question, buttons)."""
    old = current(record) or {}
    check = _start(record, name=name, phone=phone, **{k: old[k] for k in ("booking", "address") if k in old})
    texts = TEXTS[lang]
    return texts["ask"].format(name=name, phone=spaced(phone)), json.dumps({"inline_keyboard": [[
        {"text": texts[answer], "callback_data": f"{_TAP}:{answer}:{check['id']}"} for answer in (YES, NO)]]})


def parse_tap(query: dict) -> tuple[str, str] | None:
    kind, _, rest = (query.get("data") or "").partition(":")
    answer, _, check_id = rest.partition(":")
    return (answer, check_id) if kind == _TAP and answer in (YES, NO) else None


def memory_line(record: dict) -> str:
    """What the AI model must know. Never the number."""
    check = current(record)
    if not needed(record) or not check or "booking" not in check:
        return ""
    b = check["booking"]
    how = ("first send a mobile number with the button below the chat, or type it here." if channels.of(record["_id"]) == channels.TELEGRAM
           else "first fill in name and mobile number in the form on this page. Do not ask for the number in the chat.")
    return f"NOT BOOKED YET: {b['service']}, {b['date']} {language.clock(b['start_time'])}, at {check['address']}. The customer must {how}"
