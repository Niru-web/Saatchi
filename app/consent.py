"""Asks a customer before their messages and details are saved or given to the AI model. India's DPDP Act wants such a notice.

The answer is kept once for each worker: record["consent"] on Telegram and WhatsApp, chat["consent"] on the website (see web.py).
Until then only the chosen language and whose link somebody opened are saved. What they wrote waits in memory, not in the database.
"""
import json
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config, language, site, storage, workers
from .memory import CustomerMemory, customer_lock

_TZ = ZoneInfo(config.TIMEZONE)
VERSION = 1  # of the notice. Somebody who agreed to an older one is asked again
YES, NO = "consent:yes", "consent:no"  # button data
HELD_FOR, HELD_MESSAGES, HELD_PEOPLE = 24 * 3600, 5, 2000

TEXTS = {
    language.ENGLISH: {
        "notice": "To answer you and make bookings, Saatchi saves your messages, and the name, phone number and address you give. {worker} sees them. "
                  "Google Gemini (AI) reads your messages to write the answers. Nothing is sold. To have it all deleted, send /deletemydata here.",
        "ask": "Is that OK?", "yes": "Yes, OK", "no": "No", "more": "Privacy",
        "sample": "⚠️ This is a sample worker to try Saatchi. Nobody comes for a booking made here. Real workers: {find}",
        "refused": "OK, I saved nothing. If you change your mind, just write again.",
        "again": "Thank you! Please send your message once more.",
        "delete": "I have passed on your request. Your data with {worker} will be deleted.", "delete_failed": "That did not work. Please send /deletemydata again in a few minutes.",
    },
    language.TANGLISH: {
        "notice": "Ungalukku badhil solla, booking panna, unga messages, neenga kudukkura peyar, phone number, address ellam Saatchi save pannum. {worker} adha paapaar. "
                  "Badhil ezhudha Google Gemini (AI) unga messages-a padikkum. Yaarukkum vikka maattom. Ellaathaiyum delete panna inga /deletemydata anuppunga.",
        "ask": "Idhu OK-vaa?", "yes": "Aama, OK", "no": "Vendaam", "more": "Privacy",
        "sample": "⚠️ Idhu Saatchi-a try panna oru sample worker. Inga book pannina yaarum vara maattaanga. Nijamaana workers: {find}",
        "refused": "Sari, edhuvum save pannala. Manasu maarina thirumba ezhudhunga.",
        "again": "Nandri! Unga message-a innoru thadava anuppunga.",
        "delete": "Unga request-a solliten. {worker}-kitta irukka unga data delete aagum.", "delete_failed": "Adhu velai seiyala. Konja neram kazhichu thirumba /deletemydata anuppunga.",
    },
    language.TAMIL: {
        "notice": "உங்களுக்குப் பதில் சொல்லவும் புக் செய்யவும், உங்கள் செய்திகளையும் நீங்கள் கொடுக்கும் பெயர், போன் எண், முகவரியையும் Saatchi சேமிக்கும். {worker} அவற்றைப் பார்ப்பார். "
                  "பதில் எழுத Google Gemini (AI) உங்கள் செய்திகளைப் படிக்கும். யாருக்கும் விற்க மாட்டோம். எல்லாவற்றையும் நீக்க இங்கே /deletemydata என்று அனுப்புங்கள்.",
        "ask": "இது சரியா?", "yes": "ஆம், சரி", "no": "வேண்டாம்", "more": "தனியுரிமை",
        "sample": "⚠️ இது Saatchi-யை முயற்சி செய்ய ஒரு மாதிரி வேலையாள். இங்கே புக் செய்தால் யாரும் வர மாட்டார்கள். உண்மையான வேலையாட்கள்: {find}",
        "refused": "சரி, எதையும் சேமிக்கவில்லை. மனம் மாறினால் மீண்டும் எழுதுங்கள்.",
        "again": "நன்றி! உங்கள் செய்தியை இன்னொரு முறை அனுப்புங்கள்.",
        "delete": "உங்கள் கோரிக்கையைச் சொல்லிவிட்டேன். {worker} அவர்களிடம் உள்ள உங்கள் தகவல்கள் நீக்கப்படும்.", "delete_failed": "அது வேலை செய்யவில்லை. சில நிமிடங்கள் கழித்து மீண்டும் /deletemydata அனுப்புங்கள்.",
    },
    language.HINDI: {
        "notice": "आपको जवाब देने और बुकिंग करने के लिए Saatchi आपके संदेश और आपका दिया नाम, फ़ोन नंबर और पता सेव करता है। {worker} इन्हें देखते हैं। "
                  "जवाब लिखने के लिए Google Gemini (AI) आपके संदेश पढ़ता है। कुछ भी बेचा नहीं जाता। सब कुछ मिटवाने के लिए यहाँ /deletemydata भेजिए।",
        "ask": "क्या यह ठीक है?", "yes": "हाँ, ठीक है", "no": "नहीं", "more": "गोपनीयता",
        "sample": "⚠️ यह Saatchi आज़माने के लिए एक नमूना कारीगर है। यहाँ बुक करने पर कोई नहीं आएगा। असली कारीगर: {find}",
        "refused": "ठीक है, मैंने कुछ सेव नहीं किया। मन बदले तो फिर से लिखिए।",
        "again": "धन्यवाद! अपना संदेश एक बार फिर भेजिए।",
        "delete": "मैंने आपका अनुरोध पहुँचा दिया है। {worker} के पास मौजूद आपकी जानकारी मिटा दी जाएगी।", "delete_failed": "यह नहीं हुआ। कुछ मिनट बाद फिर से /deletemydata भेजिए।",
    },
}

_held: dict[str, tuple[float, list]] = {}
_lock = threading.Lock()


def given(doc: dict | None) -> bool:
    """doc: the customer's record, or the chat of the website."""
    return ((doc or {}).get("consent") or {}).get("version", 0) >= VERSION


def stamp() -> dict:
    return {"version": VERSION, "at": datetime.now(_TZ).isoformat(timespec="seconds")}


def needed(customer_id: str) -> bool:
    return not given(storage.get("customers", customer_id))


def give(customer_id: str) -> None:
    with customer_lock(customer_id):
        storage.create("customers", CustomerMemory().load(customer_id))  # does nothing for a known customer
        if not storage.change_if("customers", customer_id, {}, {"consent": stamp()}):
            raise RuntimeError("the consent was not saved")


def sample_note(lang: str) -> str:
    """'' for a real worker."""
    return TEXTS[lang]["sample"].format(find=f"{site.ADDRESS}/find") if workers.current_id() == workers.RAVI else ""


def notice(lang: str) -> str:
    """What is saved and who sees it, for the worker the code is acting for."""
    return TEXTS[lang]["notice"].format(worker=workers.current()["name"])


def question(lang: str) -> tuple[str, str]:
    """(text, buttons) for a chat."""
    t = TEXTS[lang]
    text = "\n\n".join(part for part in (sample_note(lang), notice(lang), f"{t['more']}: {site.ADDRESS}/privacy", t["ask"]) if part)
    return text, json.dumps({"inline_keyboard": [[{"text": t["yes"], "callback_data": YES}, {"text": t["no"], "callback_data": NO}]]})


def is_tap(query: dict) -> bool:
    return query.get("data") in (YES, NO)


def hold(customer_id: str, message) -> None:
    """Keep a message until they answer. Only in memory: after a restart they are asked to send it again."""
    key, now = f"{workers.current_id()}/{customer_id}", time.monotonic()
    with _lock:
        for old in [k for k, (at, _) in _held.items() if now - at > HELD_FOR]:
            del _held[old]
        if key not in _held and len(_held) >= HELD_PEOPLE:
            return
        _held[key] = now, [*_held.get(key, (0, []))[1], message][-HELD_MESSAGES:]


def take_held(customer_id: str) -> list:
    with _lock:
        return _held.pop(f"{workers.current_id()}/{customer_id}", (0, []))[1]
