"""The language buttons: /start shows them with a greeting, /language shows them again.

call(method, **params) is the Telegram API function from telegram_bot.py.
"""
import json

from . import language, storage, worker_only, workers
from .memory import CustomerMemory, customer_lock

COMMANDS = ("/start", "/language")
_TAP = "lang"  # button data: "lang:tamil"

_LABELS = {language.ENGLISH: "English", language.TAMIL: "தமிழ்", language.TANGLISH: "Tanglish", language.HINDI: "हिन्दी"}

_GREETING = (
    "Hello! I am {worker}'s assistant. Ask me about prices or book a visit here, at any time. "
    "Please choose your language:\n\n"
    "வணக்கம்! நான் {worker} அவர்களின் உதவியாளர். விலை கேட்க, புக் செய்ய எப்போது வேண்டுமானாலும் இங்கே எழுதலாம். "
    "உங்கள் மொழியைத் தேர்ந்தெடுங்கள்:")
_GREETING_ABROAD = ("Hello! I am {worker}'s assistant. Ask me about prices or book a visit here, at any time. "
                    "Just write in your own language, or choose one:")
ASK = "Please choose your language:\nஉங்கள் மொழியைத் தேர்ந்தெடுங்கள்:"
_FOR_WORKER = ("Vanakkam {worker}! Unga messages eppovum Tanglish-la dhaan varum. Language buttons customers-ku mattum.",
               "Hello {worker}! My messages to you are in English. The language buttons are only for customers.")

_SAVED = {
    language.ENGLISH: "✅ I will write to you in English. To change it, send /language.\n\nHow can I help you?",
    language.TANGLISH: "✅ Ini Tanglish-la pesuren. Maathanumna /language nu anuppunga.\n\nEnna help venum?",
    language.TAMIL: "✅ இனி தமிழில் எழுதுகிறேன். மாற்ற வேண்டுமென்றால் /language என்று அனுப்புங்கள்.\n\nஎன்ன உதவி வேண்டும்?",
    language.HINDI: "✅ अब मैं हिन्दी में लिखूँगा। बदलने के लिए /language भेजिए।\n\nमैं आपकी क्या मदद कर सकता हूँ?",
}


def handle_message(call, chat_id: str, text: str, is_worker: bool, worker_name: str) -> bool:
    """/start or /language. Returns False for every other message."""
    command = worker_only.command_name(text)
    if command not in COMMANDS:
        return False
    if is_worker:
        call("sendMessage", chat_id=chat_id, text=workers.say(*_FOR_WORKER).format(worker=worker_name))
        return True
    call("sendMessage", chat_id=chat_id, text=(_GREETING if workers.in_india() else _GREETING_ABROAD).format(worker=worker_name) if command == "/start" else ASK,
         reply_markup=buttons())
    return True


def buttons() -> str:
    row = [{"text": _LABELS[lang], "callback_data": f"{_TAP}:{lang}"} for lang in language.ALL]
    return json.dumps({"inline_keyboard": [row[:2], row[2:]]})


def saved_text(lang: str) -> str:
    return _SAVED[lang]


def is_tap(query: dict) -> bool:
    return (query.get("data") or "").partition(":")[0] == _TAP


def save(phone: str, lang: str) -> None:
    """phone: the customer's ID. Changes only this one field, so nothing else in the customer's memory can be lost."""
    with customer_lock(phone):
        storage.create("customers", CustomerMemory().load(phone))  # does nothing for a known customer
        if not storage.change_if("customers", phone, {}, {"language": lang}):
            raise RuntimeError("language was not saved")


def handle_tap(call, query: dict, is_worker: bool) -> None:
    """A tap on a language button. The customer is the chat the buttons were sent to, never something in the button."""
    chat_id = str(((query.get("message") or {}).get("chat") or {}).get("id") or "")
    lang = query["data"].partition(":")[2]
    note, saved = "", False
    if is_worker:
        note = workers.say("Language buttons customers-ku mattum.", "The language buttons are only for customers.")
    elif chat_id and lang in language.ALL:
        try:
            save(f"+{chat_id}", lang)
            note, saved = f"✅ {_LABELS[lang]}", True
        except Exception as e:  # e.g. database not reachable: the buttons stay, so they can tap again
            print("Saving the language failed:", type(e).__name__)
            note = "Please tap again. மீண்டும் அழுத்துங்கள்."
    try:
        call("answerCallbackQuery", callback_query_id=query["id"], text=note)
    except Exception as e:  # Telegram refuses this for an old tap
        print("answerCallbackQuery failed:", type(e).__name__)
    if saved:
        call("sendMessage", chat_id=chat_id, text=_SAVED[lang])
