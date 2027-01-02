"""The worker answers a customer's message: a tap on "Reply", then a text or voice note, then a tap to send.

Every answer is saved together with its customer before the worker sees it, and the "send" button names that saved
answer. So it can only go to the customer the worker was shown, whatever was tapped or written in between.

call(method, **params) is the Telegram API function from telegram_bot.py.
"""
import json
import uuid
from datetime import datetime, timedelta

from . import channels, language, storage, translate, web_chat, worker_only, workers
from .memory import customer_lock


REPLY, SEND, PLAIN, CANCEL = "reply", "reply-send", "reply-plain", "reply-no"  # button data: "reply:<message>", "reply-send:<answer>"
WAITING = "waiting"  # the one document that says whose answer the worker is writing now
WAIT_TIME = timedelta(hours=1)
MAX_LENGTH = 2500  # with the customer's message beside it, this fits into one Telegram message

FROM_WORKER = {
    language.ENGLISH: "Message from {worker}",
    language.TANGLISH: "{worker} anuppina message",
    language.TAMIL: "{worker} அனுப்பிய செய்தி",
    language.HINDI: "{worker} का संदेश",
}


def _website() -> str:
    return workers.say("Avanga website-la irukkaanga: chat page-a open pannumbodhu dhaan idha paapaanga.",
                       "They are on the website: they see this when they open the chat page.")


def can_reach(customer_id: str) -> bool:
    channel = channels.of(customer_id)
    return bool(customer_id) and (channel == channels.TELEGRAM or channel in channels.senders)


def save_message(customer_id: str, name: str, contact: str, message: str, translated: str = "") -> str:
    """Keep a passed message, so that its button knows the customer. Returns the ID for button().
    Without "kind": approvals.py sends only those that have one."""
    message_id = uuid.uuid4().hex
    storage.add("worker_inbox", {"id": message_id, "customer_phone": customer_id, "customer_name": name,
                                 "customer_contact": contact, "summary": message[:3000], "translated": translated, "at": _now().isoformat(timespec="seconds")})
    return message_id


def button(message_id: str) -> dict:
    return {"text": "💬 Reply", "callback_data": f"{REPLY}:{message_id}"}


def _now() -> datetime:
    return datetime.now(workers.tz())


def _who(doc: dict) -> str:
    return doc.get("customer_name") or doc.get("customer_contact") or workers.say("Pudhu customer", "New customer")


def translation_label() -> str:
    return workers.say("Unga language-la", "In your language")


def _customer_lines(doc: dict) -> str:
    """Which customer this is. Two can have the same name, so their number and message are shown too."""
    lines = [f"Customer: {_who(doc)}"]
    if doc.get("customer_name") and doc.get("customer_contact"):
        lines.append(doc["customer_contact"])
    message = doc["summary"]
    if doc.get("translated"):
        lines.append(f"{translation_label()}: {doc['translated'][:300]}{'...' if len(doc['translated']) > 300 else ''}")
    return "\n".join(lines + [workers.say("Avanga message: ", "Their message: ") + f"{message[:300]}{'...' if len(message) > 300 else ''}"])


_OWN_WORDS = ("Avanga message:", "Unga adutha text illa voice note", "Badhil anuppa Reply tap pannunga", "CUSTOMER MESSAGE", "BOOKING MAATHA KEKKURAANGA",
              "Their message:", "In your language:", "Unga language-la:", "Customer-ku ippadi pogum:", "The customer gets this:", "Your next text or voice note", "Tap Reply to answer", "THEY WANT TO CHANGE A BOOKING")


def _is_copy(text: str) -> bool:
    """The bot's own message to the worker, copied or forwarded as the answer. The customer must not get it."""
    return any(words in text for words in _OWN_WORDS)


def is_tap(query: dict) -> bool:
    return (query.get("data") or "").partition(":")[0] in (REPLY, SEND, PLAIN, CANCEL)


def handle_tap(call, query: dict, is_worker: bool, worker_name: str) -> None:
    message = query.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    action, _, key = query["data"].partition(":")
    note, new_text, ask = workers.say("Worker mattum dhaan badhil anuppa mudiyum.", "Only the worker can answer."), "", ""
    if is_worker:
        try:
            if action == REPLY:
                note, ask = _start(key)
            else:
                note, new_text = _finish(call, key, action, worker_name)
        except Exception as e:  # e.g. database not reachable: the buttons stay, so they can tap again
            print("Worker reply failed:", type(e).__name__)
            note = workers.say("Oru chinna problem. Konjam neram kazhichu thirumba tap pannunga.", "A small problem. Please tap again in a moment.")
    try:
        call("answerCallbackQuery", callback_query_id=query["id"], text=note)
    except Exception as e:  # Telegram refuses this for an old tap
        print("answerCallbackQuery failed:", type(e).__name__)
    if ask:
        call("sendMessage", chat_id=chat_id, text=ask)
    if new_text:
        call("editMessageText", chat_id=chat_id, message_id=message.get("message_id"), text=new_text)


def _sent_as(answer: dict) -> str:
    return f"{workers.say('Customer-ku ippadi pogum', 'The customer gets this')}:\n{answer['sent_as']}"


def _your_answer() -> str:
    return workers.say("Unga badhil", "Your answer")


def _start(message_id: str) -> tuple[str, str]:
    """Returns (short note, question for the worker)."""
    doc = storage.get("worker_inbox", message_id)
    if not doc or not can_reach(doc.get("customer_phone") or ""):
        return workers.say("Indha customer-ku inga irundhu badhil anuppa mudiyaadhu.", "This customer cannot be answered from here."), ""
    storage.add("worker_replies", {"id": WAITING, "message": message_id, "since": _now().isoformat()})
    text = workers.say(f"✍️ Badhil ezhudhunga\n\n{_customer_lines(doc)}\n\nUnga adutha text illa voice note ivangalukku. Anuppuradhukku munnaadi ungakitta kaamippen.",
                       f"✍️ Write your answer\n\n{_customer_lines(doc)}\n\nYour next text or voice note goes to them. I show it to you before I send it.")
    return "", text + (f"\n\n{_website()}" if channels.of(doc["customer_phone"]) == channels.WEB else "")


def handle_message(call, chat_id, text: str, sent_at: datetime | None = None) -> bool:
    """The worker's next message after "Reply". Only for the worker: the caller checks the account.
    Returns False when nobody waits for an answer, and for commands."""
    if text.startswith("/") or worker_only.parse_paid(text)[0]:
        return False
    waiting = storage.get("worker_replies", WAITING)
    doc = storage.get("worker_inbox", waiting["message"]) if waiting and waiting.get("message") else None
    if not doc:
        return False
    expired = (sent_at or _now()) - datetime.fromisoformat(waiting["since"]) > WAIT_TIME
    if not expired and len(text) > MAX_LENGTH:
        call("sendMessage", chat_id=chat_id, text=workers.say(f"Badhil romba neelam ({len(text)} letters). {MAX_LENGTH} letters-kulla thirumba anuppunga.",
                                                                 f"The answer is too long ({len(text)} letters). Please send at most {MAX_LENGTH}."))
        return True
    if not expired and _is_copy(text):
        call("sendMessage", chat_id=chat_id, text=workers.say(
            f"Idhu naan ungalukku anuppina message-oda copy, so customer-ku anuppala. {_who(doc)}-ku enna sollanumo, adha mattum ezhudhi anuppunga.",
            f"This is a copy of my message to you, so I did not send it. Please write only what you want to tell {_who(doc)}."))
        return True
    answer = {"id": uuid.uuid4().hex, "customer_phone": doc["customer_phone"], "customer_name": doc.get("customer_name"),
              "customer_contact": doc.get("customer_contact"), "summary": doc["summary"], "translated": doc.get("translated") or "", "text": text, "at": _now().isoformat()}
    if not expired:
        try:
            found = translate.for_customer(text, storage.get("customers", doc["customer_phone"]))
        except Exception as e:  # the answer itself matters more
            print("Translating the answer failed:", type(e).__name__)
            found = translate.Result(failed=True)
        answer["sent_as"] = found.text
        storage.add("worker_replies", answer)
        note = f"\n\n{_sent_as(answer)}" if found.text else ""
        if found.failed:
            note = "\n\n" + workers.say("⚠️ Translate panna mudiyala. Neenga ezhudhunadhu appadiye pogum.", "⚠️ I could not translate this. They get it as you wrote it.")
        website = f"\n\n{_website()}" if channels.of(doc["customer_phone"]) == channels.WEB else ""
        call("sendMessage", chat_id=chat_id, text=f"{workers.say('Idha anuppalaama?', 'Shall I send this?')}\n\n{_customer_lines(doc)}\n\n{_your_answer()}:\n{text}{note}{website}",
             reply_markup=json.dumps({"inline_keyboard": [[
                 {"text": workers.say("✅ Anuppu", "✅ Send"), "callback_data": f"{SEND}:{answer['id']}"},
                 *([{"text": workers.say("Translate illaama", "Not translated"), "callback_data": f"{PLAIN}:{answer['id']}"}] if found.text else []),
                 {"text": workers.say("❌ Vendaam", "❌ No"), "callback_data": f"{CANCEL}:{answer['id']}"}]]}))
    # Last: when something above failed, the worker can just send it again. Unless they tapped another "Reply" meanwhile
    storage.change_if("worker_replies", WAITING, {"message": waiting["message"], "since": waiting["since"]}, {"message": ""})
    if expired:
        call("sendMessage", chat_id=chat_id, text=workers.say(
            f"{_who(doc)}-ku badhil ezhudha 1 mani neram mudinjidhu, edhuvum anuppala. Anuppanumna avanga message-la Reply thirumba tap pannunga.",
            f"The hour to answer {_who(doc)} is over, and nothing was sent. To answer, tap Reply under their message again."))
    return not expired


def _finish(call, answer_id: str, action: str, worker_name: str) -> tuple[str, str]:
    """Returns (short note, new text for the worker's message or '' to leave it and its buttons)."""
    answer = storage.get("worker_replies", answer_id)
    if not answer or not answer.get("customer_phone"):
        return workers.say("Indha badhil kedaikala.", "I cannot find this answer."), ""
    if not storage.claim("worker_replies", answer_id, "closed"):  # a second tap never sends it twice
        return workers.say("Idhu already mudinjidhu.", "This is already done."), ""
    translated = answer.get("sent_as") if action == SEND else ""
    shown = f"{_customer_lines(answer)}\n\n{_your_answer()}:\n{answer['text']}" + (f"\n\n{_sent_as(answer)}" if translated else "")
    if action == CANCEL:
        return workers.say("Anuppala.", "Not sent."), workers.say("❌ Anuppala. Vera badhil ezhudha, avanga message-la Reply thirumba tap pannunga.",
                                                                  "❌ Not sent. To write another answer, tap Reply under their message again.") + f"\n\n{shown}"
    customer = answer["customer_phone"]
    try:
        _deliver(call, customer, answer["text"], worker_name, translated)
    except Exception as e:
        if channels.cannot_deliver(e):
            if channels.of(customer) == channels.WHATSAPP:
                return workers.say("Poga mudiyala.", "Not delivered."), (workers.say(
                    "❌ WhatsApp-la message poga mudiyala. Customer kadaisiya ezhudhi 24 mani neram aagi irundha WhatsApp vidaadhu. Avangala phone-la koopidunga.",
                    "❌ WhatsApp did not deliver this. It does not allow it when the customer last wrote more than 24 hours ago. Please call them.") + f"\n\n{shown}")
            return workers.say("Poga mudiyala.", "Not delivered."), workers.say("❌ Customer-ku message poga mudiyala. Avanga bot-a block panni irukkalaam.",
                                                              "❌ The customer did not get it. Perhaps they have blocked the bot.") + f"\n\n{shown}"
        print("Worker reply failed:", type(e).__name__)
        storage.release("worker_replies", answer_id, "closed")
        return workers.say("Customer-ku message pogala. Konjam neram kazhichu thirumba tap pannunga.", "My message did not reach the customer. Please tap again in a moment."), ""
    try:
        _remember(customer, answer["text"])
    except Exception as e:  # the customer already has the message, so never send it twice
        print("Saving the worker's reply failed:", type(e).__name__)
    website = f"\n\n{_website()}" if channels.of(customer) == channels.WEB else ""
    sent = workers.say("Anuppiten.", "Sent.")
    return sent, f"✅ {sent}\n\n{shown}{website}"


def _deliver(call, customer: str, text: str, worker_name: str, translated: str = "") -> None:
    lang = language.of_customer(storage.get("customers", customer))
    if translated:
        text = f"{translated}\n\n{translate.ORIGINAL[lang]}:\n{text}"
    if channels.of(customer) == channels.WEB:
        web_chat.reply(customer, text, kind="worker")  # the page writes the worker's name above it
        return
    title = FROM_WORKER[lang].format(worker=worker_name)
    channels.deliver(lambda chat_id, t: call("sendMessage", chat_id=chat_id, text=t), customer, f"💬 {title}:\n\n{text}")


def _remember(customer: str, text: str) -> None:
    """For the AI, see context.py. Not as a turn: the AI would take the worker's words for its own."""
    with customer_lock(customer):
        record = storage.get("customers", customer)
        if record:
            replies = [*record.get("worker_replies", []), {"text": text, "at": _now().isoformat(timespec="seconds")}]
            storage.change_if("customers", customer, {}, {"worker_replies": replies[-5:]})
