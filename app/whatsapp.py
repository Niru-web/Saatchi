"""WhatsApp for customers, with Meta's Cloud API. Workers stay on Telegram.

Meta calls POST /webhook/whatsapp for every message. All workers share one number, so routing.py decides whose customer
somebody is, as on Telegram: a worker's link is wa.me/<number>?text=Hi w_<worker>, and the "w_<worker>" in the text counts.

people (see routing.py) has one document for each customer here, with two more fields:
    {id: "whatsapp:+91...", wrote_at, last_ids: [messages that were answered already]}
and one that remembers who a WhatsApp user ID is: {id: "whatsapp:IN.123", customer: "whatsapp:+91..."}. A person with a
username can write without a number. Somebody who never showed one is known by the user ID only.
"""
import contextlib
import hashlib
import hmac
import json
import re
import threading
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from fastapi import BackgroundTasks, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse

import telegram_bot

from . import address_check, channels, cleanup, config, consent, contact_check, language, language_menu, limits, post_job, routing, same_service
from . import signup, site, storage, web, web_code, worker_only, workers
from .agent import not_finished_text

API = "https://graph.facebook.com/v23.0"
PATH = "/webhook/whatsapp"
MAX_BODY = 3_000_000
MAX_AUDIO = 5_000_000
WINDOW = timedelta(hours=23, minutes=55)  # Meta allows free texts for 24 hours after the customer's last message
SAMPLE = "wa:sample"  # button data
_LINK = re.compile(rf"(?<!\S){routing.LINK}([a-z0-9][a-z0-9-]{{1,39}})(?![\w-])", re.IGNORECASE)

CHOOSE = (
    "Welcome to Saatchi! To book a worker, please open the link that the worker gave you, or find one: " + site.ADDRESS + "/find\n\n"
    "To try Saatchi with a sample electrician, tap the button.\n\n"
    "Worker-a book panna, avanga kudutha link-a open pannunga. Saatchi-a try panna, button-a tap pannunga.\n\n"
    "வேலையாளை புக் செய்ய, அவர் கொடுத்த லிங்கைத் திறக்கவும். Saatchi-யை முயற்சி செய்ய, பட்டனை அழுத்தவும்.\n\n"
    "कारीगर बुक करने के लिए उनका दिया हुआ लिंक खोलिए। Saatchi आज़माने के लिए बटन दबाइए।\n\n"
    f"Are you a worker? Join here: {site.BOT}?start=join")
ONLY_TEXT = {
    language.ENGLISH: "I can read only text and voice notes here. Please write or say what you need.",
    language.TANGLISH: "Inga text and voice note mattum dhaan ennaala padikka mudiyum. Ungalukku enna venum nu ezhudhunga illa sollunga.",
    language.TAMIL: "இங்கே உரையையும் வாய்ஸ் நோட்டையும் மட்டுமே என்னால் படிக்க முடியும். உங்களுக்கு என்ன வேண்டும் என்று எழுதுங்கள் அல்லது சொல்லுங்கள்.",
    language.HINDI: "यहाँ मैं सिर्फ़ टेक्स्ट और वॉइस नोट समझ सकता हूँ। आपको क्या चाहिए, लिखिए या बोलिए।",
}
_CHOICES = {language.ENGLISH: "Choose", language.TANGLISH: "Select", language.TAMIL: "தேர்ந்தெடு", language.HINDI: "चुनिए"}

_lock = threading.Lock()
_per_minute, _per_day = limits.Window(10, 60), limits.Window(100, 86400)
seen = {"messages": 0, "last_error": None}  # since the start, for /health/whatsapp


class WindowClosed(channels.NoSender):
    """More than 24 hours since the customer wrote, and there is no approved template to use instead."""


def missing() -> list[str]:
    return [name for name in ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN")
            if not getattr(config, name)]


def link(worker_id: str) -> str:
    """'' until WHATSAPP_NUMBER is set: the number for testing answers only a few people."""
    number = re.sub(r"\D", "", config.WHATSAPP_NUMBER)
    return f"https://wa.me/{number}?text={quote(f'Hi {routing.LINK}{worker_id}')}" if number else ""


# --- Sending --------------------------------------------------------------------------------------------------------

def _api(url: str, data: bytes | None = None, content_type: str = "application/json") -> bytes:
    headers = {"Authorization": f"Bearer {config.WHATSAPP_TOKEN}", **({"Content-Type": content_type} if data is not None else {})}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=60) as resp:
            return resp.read(MAX_AUDIO + 1)
    except urllib.error.HTTPError as e:
        try:
            _failed(json.loads(e.read())["error"]["code"])
        except (ValueError, KeyError, TypeError):
            _failed(f"HTTP {e.code}")
        raise


def _failed(code) -> None:
    """Only Meta's error number: its text can contain the customer's."""
    seen["last_error"] = {"code": code, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    print("WhatsApp error:", code)


def _message(customer_id: str, kind: str, content: dict) -> None:
    who = customer_id.partition(":")[2]
    to = {"to": who.lstrip("+")} if who.startswith("+") else {"recipient": who}
    _api(f"{API}/{config.WHATSAPP_PHONE_NUMBER_ID}/messages", json.dumps(
        {"messaging_product": "whatsapp", "recipient_type": "individual", **to, "type": kind, kind: content}).encode())


def _window_open(customer_id: str) -> bool:
    wrote_at = (storage.get("people", customer_id) or {}).get("wrote_at")
    return bool(wrote_at) and datetime.now(timezone.utc) - datetime.fromisoformat(wrote_at) < WINDOW


def send(customer_id: str, text: str, buttons: str = "") -> None:
    """buttons: the same JSON as for Telegram. Also how reminders and the worker's answers arrive, see channels.deliver()"""
    text = re.sub(r"\*\*(.+?)\*\*", r"*\1*", text)
    if not _window_open(customer_id):
        if not config.WHATSAPP_TEMPLATE:
            raise WindowClosed("whatsapp")
        # One line: Meta allows no line breaks in the variable parts
        parts = (workers.current()["name"], " ".join(text.split())[:900])
        _message(customer_id, "template", {"name": config.WHATSAPP_TEMPLATE, "language": {"code": "en"}, "components": [
            {"type": "body", "parameters": [{"type": "text", "text": p} for p in parts]}]})
        return
    choices = [b for row in json.loads(buttons)["inline_keyboard"] for b in row if "callback_data" in b] if buttons else []
    if not choices:
        for start in range(0, len(text), 4096):
            _message(customer_id, "text", {"body": text[start:start + 4096]})
        return
    ids = [b["callback_data"] for b in choices]
    with contextlib.suppress(storage.NoWorker):  # a choice that belongs to no worker
        ids = [routing.mark(i) for i in ids]
    titles = [b["text"] for b in choices]
    if len(choices) <= 3 and len(text) <= 1024 and max(map(len, titles)) <= 20:
        action = {"buttons": [{"type": "reply", "reply": {"id": i, "title": t}} for i, t in zip(ids, titles)]}
        _message(customer_id, "interactive", {"type": "button", "body": {"text": text}, "action": action})
        return
    # A list shows more choices, and longer ones with their whole text below
    rows = [{"id": i, "title": t[:24], **({"description": t[:72]} if len(t) > 24 else {})} for i, t in zip(ids, titles)]
    _message(customer_id, "interactive", {"type": "list", "body": {"text": text[:4096]}, "action": {
        "button": _CHOICES[language.detect(text) or language.ENGLISH], "sections": [{"title": "Saatchi", "rows": rows[:10]}]}})


def send_pdf(customer_id: str, name: str, pdf: bytes) -> None:
    boundary = uuid.uuid4().hex
    body = b"".join([
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"messaging_product\"\r\n\r\nwhatsapp\r\n".encode(),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"type\"\r\n\r\napplication/pdf\r\n".encode(),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\nContent-Type: application/pdf\r\n\r\n".encode(),
        pdf, f"\r\n--{boundary}--\r\n".encode()])
    media = json.loads(_api(f"{API}/{config.WHATSAPP_PHONE_NUMBER_ID}/media", body, f"multipart/form-data; boundary={boundary}"))
    _message(customer_id, "document", {"id": media["id"], "filename": name})


# --- Receiving ------------------------------------------------------------------------------------------------------

def _customer(message: dict, contact: dict) -> str:
    """The customer's ID. It stays the same when WhatsApp stops showing the number of somebody we know."""
    user_id, phone = message.get("from_user_id") or contact.get("user_id"), message.get("from")
    known = (storage.get("people", f"{channels.WHATSAPP}:{user_id}") or {}).get("customer") if user_id else None
    if known:
        return known
    customer = channels.customer_id(f"{channels.WHATSAPP}:{f'+{phone}' if phone else user_id}")
    if user_id:
        routing.save(f"{channels.WHATSAPP}:{user_id}", customer=customer)
    return customer


def _is_new(customer: str, message: dict) -> bool:
    """Meta sends a message again when it is not sure that it arrived, for up to 7 days."""
    sent_at = datetime.fromtimestamp(int(message["timestamp"]), timezone.utc)
    if datetime.now(timezone.utc) - sent_at > WINDOW:
        return False
    with _lock:
        person = storage.get("people", customer) or {}
        ids = person.get("last_ids") or []
        if message["id"] in ids:
            return False
        routing.save(customer, last_ids=[*ids, message["id"]][-30:], wrote_at=max(sent_at.isoformat(), person.get("wrote_at") or ""))
    return True


def receive(agent, payload: dict) -> None:
    for change in (c for entry in payload.get("entry") or [] for c in entry.get("changes") or []):
        value = change.get("value") or {}
        if change.get("field") != "messages" or (value.get("metadata") or {}).get("phone_number_id") != config.WHATSAPP_PHONE_NUMBER_ID:
            continue
        for status in value.get("statuses") or []:
            for error in status.get("errors") or []:
                _failed(error.get("code"))
        contact = (value.get("contacts") or [{}])[0]
        for message in value.get("messages") or []:
            seen["messages"] += 1
            customer = ""
            try:
                customer = _customer(message, contact)
                if message.get("type") not in ("reaction", "system", "unsupported") and _is_new(customer, message):
                    _handle(agent, customer, contact, message)
            except Exception as e:
                print("WhatsApp message failed:", type(e).__name__)
                with contextlib.suppress(Exception):
                    _message(customer, "text", {"body": telegram_bot.error_text(telegram_bot.PROBLEM, customer)})


def _sender(customer: str, contact: dict) -> str:
    """For the worker: 'Meena (+91 98765 43210)'"""
    profile = contact.get("profile") or {}
    name = contact_check.clean_name(profile.get("name") or "")
    shown = contact_check.whatsapp_number(customer) or (f"@{profile['username']}" if profile.get("username") else "")
    return " ".join(p for p in (name, f"({shown})" if shown else "") if p)


def _handle(agent, customer: str, contact: dict, message: dict) -> None:
    kind = message["type"]
    if kind == "interactive":
        chosen = message["interactive"]
        chosen = chosen.get(chosen.get("type")) or {}
        _tap(agent, customer, chosen.get("id") or "", chosen.get("title") or "")
        return
    text = (message.get("text") or {}).get("body") or (message.get("button") or {}).get("text") or ""  # button: on a template
    text = text.strip()[:2000]
    linked = _LINK.search(text)
    if linked:
        _open(customer, linked[1].lower())
        return
    if not routing.knows(customer):
        send(customer, CHOOSE, json.dumps({"inline_keyboard": [[{"text": "Try the sample", "callback_data": SAMPLE}]]}))
        return
    worker_id = routing.of_message(customer, telegram_bot.WORKER_CHAT_ID, text)
    if not routing.is_open(worker_id):
        send(customer, signup.CLOSED)
        return
    with workers.acting_for(worker_id):
        if not (_per_minute.take(customer) and _per_day.take(customer)):
            words = web.TEXTS[telegram_bot.lang_of(customer, text)]
            send(customer, f"{words['limit']}\n\n{words['not_passed']}".format(worker=agent.worker["name"]))
            return
        sender = _sender(customer, contact)
        if kind in ("audio", "voice") and _ask_consent(customer, contact, message):  # before the AI model hears it
            return
        if kind in ("audio", "voice"):
            text = _voice(agent, customer, sender, message.get(kind) or {})
        elif not text:
            send(customer, ONLY_TEXT[telegram_bot.lang_of(customer)])
            return
        if text:
            _text(agent, customer, sender, text, contact, message)


def _voice(agent, customer: str, sender: str, voice: dict) -> str:
    """The spoken words. '' when they could not be read: then the worker is told that somebody wrote."""
    try:
        file = json.loads(_api(f"{API}/{voice['id']}"))
        audio = _api(file["url"])
        if len(audio) > MAX_AUDIO:
            raise ValueError("too long")
        text = telegram_bot.transcribe(agent.client, audio, (file.get("mime_type") or "audio/ogg").partition(";")[0])
        if text:
            return text
    except Exception as e:
        print("WhatsApp voice note failed:", type(e).__name__)
    name = (storage.get("customers", customer) or {}).get("name") or ""
    passed = telegram_bot.pass_to_worker(name, sender, "(WhatsApp voice note, ennaala kekka mudiyala)", customer)
    send(customer, not_finished_text(telegram_bot.lang_of(customer), True, agent.worker["name"]) if passed
         else telegram_bot.error_text(telegram_bot.VOICE, customer))
    return ""


def _call(method: str, chat_id: str, text: str, reply_markup: str = "") -> None:
    """For language_menu.py, which writes with Telegram's sendMessage."""
    send(chat_id, text, reply_markup)


def _open(customer: str, worker_id: str) -> None:
    """Somebody came with a worker's link: from now on they write to this worker, until they open another one."""
    if not routing.is_open(worker_id):
        send(customer, signup.NO_LINK)
        return
    routing.become_customer(customer, worker_id)
    with workers.acting_for(worker_id):
        language_menu.handle_message(_call, customer, "/start", False, workers.current()["name"])


def _text(agent, customer: str, sender: str, text: str, contact: dict, message: dict) -> None:
    """In the same order as on Telegram: language, PAID and commands, CONFIRM and rating, then the AI model."""
    name = agent.worker["name"]
    if language_menu.handle_message(_call, customer, text, False, name):
        return
    answer = cleanup.asked_by_customer(customer, text)
    if answer:
        send(customer, answer)
        return
    is_paid, job_id = worker_only.parse_paid(text)
    paid = telegram_bot.customer_paid(customer, job_id, name) if is_paid else ""
    if paid:
        send(customer, paid)
        return
    if worker_only.command_name(text) in worker_only.COMMANDS or job_id:
        send(customer, worker_only.customer_text("refused", storage.get("customers", customer), name))
        return
    handled, reply, pdf = post_job.handle_customer_post_job_reply(customer, text)
    if handled:
        if pdf:
            try:
                send_pdf(customer, pdf.name, pdf.read_bytes())
            except Exception as e:  # CONFIRM is saved already, so they must still hear how to pay
                print("WhatsApp invoice failed:", type(e).__name__)
        send(customer, reply)
        return
    if _ask_consent(customer, contact, message):
        return
    answer = web_code.asked(customer, text, telegram_bot.lang_of(customer))
    if answer:
        send(customer, *answer)
        return
    reply = agent.handle_message(customer, text, sender)
    _answer(agent, customer, reply, text)


def _ask_consent(customer: str, contact: dict, message: dict) -> bool:
    """True when this customer has not agreed yet: then they are asked, and the message waits."""
    if not consent.needed(customer):
        return False
    consent.hold(customer, (contact, message))
    send(customer, *consent.question(telegram_bot.lang_of(customer, (message.get("text") or {}).get("body") or "")))
    return True


def _consent_tap(agent, customer: str, yes: bool) -> None:
    if yes:
        consent.give(customer)
    held = consent.take_held(customer)
    if not yes or not held:
        send(customer, consent.TEXTS[telegram_bot.lang_of(customer)]["again" if yes else "refused"])
        return
    for contact, message in held:
        _handle(agent, customer, contact, message)


def _tap(agent, customer: str, data: str, title: str) -> None:
    if data == SAMPLE:
        _open(customer, workers.RAVI)
        return
    query = {"data": data}
    worker_id = routing.split_tap(query)
    if not routing.is_open(worker_id):
        send(customer, signup.CLOSED)
        return
    with workers.acting_for(worker_id):
        if consent.is_tap(query):
            _consent_tap(agent, customer, query["data"] == consent.YES)
            return
        lang = query["data"].partition(":")[2]
        if language_menu.is_tap(query) and lang in language.ALL:
            language_menu.save(customer, lang)
            send(customer, language_menu.saved_text(lang))
            return
        for check in (address_check, same_service):
            found = check.parse_tap(query)
            if found:
                _answer(agent, customer, agent.booking_tap(customer, check, *found)[1], title)
                return


def _answer(agent, customer: str, reply: str, said: str) -> None:
    jobs, buttons = list(agent.new_jobs), agent.buttons
    try:
        send(customer, telegram_bot.with_sample_note(agent, customer, reply), buttons)
    finally:  # the worker must know, also when the customer's message failed
        if jobs:
            telegram_bot.notify_worker(said, jobs)
        try:
            telegram_bot.send_waiting()
        except Exception as e:  # the Telegram loop tries again
            print("Worker requests check failed:", type(e).__name__)


# --- The web addresses ----------------------------------------------------------------------------------------------

# Meta asks for the address of such a page before an app can receive messages
PRIVACY = """<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Privacy - Saatchi</title>
<style>body{font:17px/1.6 system-ui,sans-serif;max-width:40rem;margin:2rem auto;padding:0 1rem}</style>
<h1>Privacy at Saatchi</h1>
<p>Saatchi answers customers for electricians, plumbers and other workers, on Telegram, WhatsApp and this website.</p>
<h2>What is saved</h2><p>Your messages, and what you tell Saatchi for a booking: name, address, the work, the time. On Telegram also your Telegram ID, on WhatsApp your number or
WhatsApp user ID, on the website the number you enter. If Telegram or WhatsApp confirms the same number, or you enter a code from there on the website,
your details and bookings with that worker are used in all these chats. After the job: the invoice, whether it was paid, and your rating.</p>
<h2>What it is used for</h2><p>To answer you, to make and remind you of bookings, and for the invoice and its payment. Before you agree, Saatchi keeps only the language you chose and whose link you opened. It is not sold and not used for advertising.</p>
<h2>Who gets it</h2><p>The worker you write to. To run the service, messages and bookings also pass through Google Gemini (understands messages and voice notes),
MongoDB Atlas (database), Render (server), and Telegram or Meta (WhatsApp), when you write there. A rating and its text can be shown on the worker's page.</p>
<h2>Changing your mind, and deleting your data</h2><p>Send /deletemydata in the chat with the worker. The request goes to the person who runs Saatchi, who deletes your data. The worker keeps the
amount and the star rating of a finished job, without your name, number and address. Copies of the database are made every day for emergencies and are open only to that person. A deleted chat can still be in an older copy.</p>
<p><a href="/">Saatchi</a></html>"""


def add_to(app, agent) -> None:
    ready = not missing()
    if ready:
        channels.senders[channels.WHATSAPP] = send

    @app.get("/privacy", response_class=HTMLResponse)
    def privacy():
        return PRIVACY

    @app.get("/health/whatsapp")
    def health():
        """To see what is wrong while setting it up. Names of settings only, never their values."""
        return {"ready": ready, "missing": missing(), "template": bool(config.WHATSAPP_TEMPLATE), **seen}

    @app.get(PATH)
    def verify(request: Request):
        """Meta asks this once, when the address is entered in the app dashboard."""
        q = request.query_params
        if not config.WHATSAPP_VERIFY_TOKEN or q.get("hub.mode") != "subscribe" or not hmac.compare_digest(
                q.get("hub.verify_token", "").encode(), config.WHATSAPP_VERIFY_TOKEN.encode()):
            raise HTTPException(403, "Wrong verify token")
        return PlainTextResponse(q.get("hub.challenge", ""))

    @app.post(PATH)
    async def webhook(request: Request, tasks: BackgroundTasks):
        if not ready:
            raise HTTPException(503, "WhatsApp is not set up")
        size = request.headers.get("content-length", "")
        if not size.isdecimal() or int(size) > MAX_BODY:
            raise HTTPException(413, "Too long")
        body = await request.body()
        expected = "sha256=" + hmac.new(config.WHATSAPP_APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(request.headers.get("x-hub-signature-256", "").encode(), expected.encode()):
            raise HTTPException(403, "Invalid signature")
        tasks.add_task(receive, agent, json.loads(body))  # after the answer: Meta does not wait for the AI model
        return {}
