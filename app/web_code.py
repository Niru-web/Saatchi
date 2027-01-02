"""A customer of Telegram or WhatsApp proves on the website who they are: /webcode there gives a code, and they type it in the website chat.

The code is for one worker, works once and for ten minutes. Kept in memory: after a restart they ask for a new one. Wrong codes are limited,
for each visitor and for all of them, because a visitor can come back with a new cookie.
"""
import re
import secrets
import threading
import time

from . import channels, contact_check, language, limits, same_person, storage, worker_only, workers

COMMAND = "/webcode"
VALID_FOR = 600
_TYPED = re.compile(r"web[\s-]*(\d{6})", re.IGNORECASE)

TEXTS = {
    language.ENGLISH: {
        "code": "Your code for the website: {code}\n\nType it in the chat with {worker} on the Saatchi website within 10 minutes. Whoever has this code sees your address and bookings there, so never give it to anybody.",
        "need": "First send your own mobile number with the button below. Then send /webcode again.",
        "hidden": "WhatsApp does not show me your number, so I cannot make a code.",
        "wrong": "This code is wrong or too old. Send /webcode again in your other chat with {worker} and type the new code here.",
        "many": "Too many wrong codes. Please try again in an hour.",
        "linked": "✅ Welcome back! Your bookings from the other chat are here too.",
    },
    language.TANGLISH: {
        "code": "Website-ku unga code: {code}\n\nSaatchi website-la {worker}-oda chat-la 10 nimishathukkulla idha type pannunga. Indha code irukkuravanga unga address, bookings paaka mudiyum, so yaarukkum kudukkaadheenga.",
        "need": "Mudhalla keezha irukka button-a tap panni unga sondha mobile number anuppunga. Apram thirumba /webcode anuppunga.",
        "hidden": "WhatsApp unga number-a enakku kaamikkala, so code kudukka mudiyala.",
        "wrong": "Indha code thappu illa pazhasu. {worker}-oda unga innoru chat-la thirumba /webcode anuppi, pudhu code-a inga type pannunga.",
        "many": "Romba thappu code vandhuduchu. Oru mani neram kazhichu try pannunga.",
        "linked": "✅ Thirumba vandhadhukku nandri! Innoru chat-la irukka unga bookings ippo ingayum irukku.",
    },
    language.TAMIL: {
        "code": "இணையதளத்திற்கான உங்கள் குறியீடு: {code}\n\nSaatchi இணையதளத்தில் {worker} அவர்களுடனான சாட்டில் 10 நிமிடங்களுக்குள் இதை எழுதுங்கள். இந்தக் குறியீடு உள்ளவர் உங்கள் முகவரியையும் புக்கிங்குகளையும் பார்க்கலாம், அதனால் யாரிடமும் கொடுக்காதீர்கள்.",
        "need": "முதலில் கீழே உள்ள பட்டனைத் தட்டி உங்கள் சொந்த மொபைல் எண்ணை அனுப்புங்கள். பிறகு மீண்டும் /webcode அனுப்புங்கள்.",
        "hidden": "WhatsApp உங்கள் எண்ணை எனக்குக் காட்டவில்லை, அதனால் குறியீடு தர முடியவில்லை.",
        "wrong": "இந்தக் குறியீடு தவறு அல்லது பழையது. {worker} அவர்களுடனான உங்கள் மற்றொரு சாட்டில் மீண்டும் /webcode அனுப்பி, புதிய குறியீட்டை இங்கே எழுதுங்கள்.",
        "many": "தவறான குறியீடுகள் அதிகமாக வந்துவிட்டன. ஒரு மணி நேரம் கழித்து முயற்சி செய்யுங்கள்.",
        "linked": "✅ மீண்டும் வந்ததற்கு நன்றி! மற்றொரு சாட்டில் உள்ள உங்கள் புக்கிங்குகள் இங்கேயும் உள்ளன.",
    },
    language.HINDI: {
        "code": "वेबसाइट के लिए आपका कोड: {code}\n\nइसे 10 मिनट के अंदर Saatchi वेबसाइट पर {worker} के साथ चैट में लिखिए। जिसके पास यह कोड है वह वहाँ आपका पता और बुकिंग देख सकता है, इसलिए इसे किसी को मत दीजिए।",
        "need": "पहले नीचे के बटन से अपना खुद का मोबाइल नंबर भेजिए। फिर दोबारा /webcode भेजिए।",
        "hidden": "WhatsApp मुझे आपका नंबर नहीं दिखाता, इसलिए मैं कोड नहीं दे सकता।",
        "wrong": "यह कोड गलत या पुराना है। {worker} के साथ अपनी दूसरी चैट में फिर से /webcode भेजिए और नया कोड यहाँ लिखिए।",
        "many": "बहुत सारे गलत कोड आ गए। एक घंटे बाद कोशिश कीजिए।",
        "linked": "✅ फिर से स्वागत है! दूसरी चैट की आपकी बुकिंग अब यहाँ भी हैं।",
    },
}

_codes: dict[tuple[str, str], tuple[float, str]] = {}  # (worker, code) -> (valid until, number)
_lock = threading.Lock()
_wrong, _wrong_all = limits.Window(5, 3600), limits.Window(30, 3600)


def _make(phone: str) -> str:
    worker_id, now = workers.current_id(), time.monotonic()
    with _lock:
        for key in [k for k, (until, number) in _codes.items() if until < now or (k[0], number) == (worker_id, phone)]:
            del _codes[key]  # the newest code of a person is the only one
        while True:
            code = f"{secrets.randbelow(1_000_000):06}"
            if (worker_id, code) not in _codes:
                _codes[worker_id, code] = now + VALID_FOR, phone
                return f"WEB-{code}"


def asked(customer_id: str, text: str, lang: str) -> tuple[str, str] | None:
    """(answer, buttons) to /webcode on Telegram or WhatsApp, None for every other message. Only after the customer agreed to consent.py."""
    if worker_only.command_name(text) != COMMAND:
        return None
    phone, words = same_person.number(storage.get("customers", customer_id)), TEXTS[lang]
    if phone:
        return words["code"].format(code=_make(phone), worker=workers.current()["name"]), ""
    if channels.of(customer_id) == channels.TELEGRAM:
        return words["need"], contact_check.keyboard(lang)
    return words["hidden"], ""


def typed(text: str) -> str:
    """The six digits when a website message is a code and nothing else. The letters in front tell it from a PIN code."""
    found = _TYPED.fullmatch(text.strip())
    return found[1] if found else ""


def use(visitor: str, code: str) -> tuple[str, str]:
    """(number, '') once for a right code, otherwise ('', "wrong" or "many")."""
    worker_id = workers.current_id()
    if not _wrong.free(f"{worker_id}/{visitor}") or not _wrong_all.free(worker_id):
        return "", "many"
    with _lock:
        until, phone = _codes.pop((worker_id, code), (0, ""))
    if phone and until >= time.monotonic():
        return phone, ""
    _wrong.take(f"{worker_id}/{visitor}")
    _wrong_all.take(worker_id)
    return "", "wrong"
