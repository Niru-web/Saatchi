"""One-tap worker approval: sends escalated requests to the worker with YES / NO buttons on Telegram,
and tells the customer what the worker answered.

call(method, **params) is the Telegram API function from telegram_bot.py.
"""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from . import bookings, calendar_tool, channels, config, language, storage, web_chat, worker_jobs, worker_reply, workers
from .channels import cannot_deliver as _cannot_deliver
from .memory import CustomerMemory, customer_lock
from .ticket import buttons as ticket_buttons

_TZ = ZoneInfo(config.TIMEZONE)

YES, NO = "yes", "no"
STATUS = {YES: "approved", NO: "declined"}
TITLES = {"job": "🙋 UNGA OK VENUM", "emergency": "🚨 EMERGENCY", "other": "📩 CUSTOMER MESSAGE",
          "change": "🔁 BOOKING MAATHA KEKKURAANGA"}


def _start(booking: dict) -> str:
    return f"{booking['date']}T{booking['start_time']}"


def worker_text(ticket: dict) -> str:
    lines = [TITLES[ticket["kind"]], "", f"Customer: {ticket.get('customer_name') or 'Pudhu customer'}"]
    if ticket.get("customer_contact"):
        lines.append(ticket["customer_contact"])
    if ticket.get("customer_address"):
        lines.append(f"Address: {ticket['customer_address']}")
    booking = ticket.get("booking")
    if booking:
        lines.append(f"Neram: {bookings.when(_start(booking))}")
    lines += [f"Velai: {ticket['summary']}", f"Reason: {ticket['reason']}"]
    quote = ticket.get("quote")
    if quote:
        lines.append("")
        lines += [f"• {q['item']} x{q['qty']}: " + ("vilai podala" if q["amount"] is None else f"₹{q['amount']}") for q in quote["lines"]]
        if quote["labour_total"] is None:
            lines.append("Indha velaikku neenga vilai podala. Customer-ku vilai solla \"Reply\" tap pannunga. Vilai poda: /prices")
        else:
            lines.append(f"Labour quote: ₹{quote['labour_total']}")
    if ticket["kind"] == "change":
        lines += ["", "YES tap pannina naan booking-a " + ("maathi" if ticket["change"]["new_start"] else "cancel panni")
                  + ", customer-kitta solliduven. NO-na booking appadiye irukkum."]
    elif ticket["kind"] != "other":
        lines += ["", "YES tap pannina naan indha nerathukku book panni, customer-kitta solliduven." if booking else "Indha velai eduthukalaama?"]
    return "\n".join(lines)[:3500]  # Telegram allows 4096 characters


_CUSTOMER_TEXT = {
    language.TANGLISH: {
        "emergency_yes": ("✅ {worker} unga emergency request-a paathu OK sollitaaru.\n\n"
                          "Main switch off-laye vainga, board pakkam pogaadheenga. "
                          "Unga address and phone number inga anuppunga."),
        "emergency_no": ("❌ Sorry, {worker}-aala ippo vara mudiyala.\n\n"
                         "Main switch off-laye vainga, vera electrician-a udane koopidunga."),
        "price": "Labour quote: ₹{total} (parts extra, final price on site)\n",
        "job_yes": ("✅ {worker} unga velaikku OK sollitaaru!\n\nVelai: {summary}\n{price}\n"
                    "Endha naal, enna neram varanum nu sollunga, book pannidaren."),
        "job_no": ("❌ Sorry, {worker}-aala indha velai ippo eduthuka mudiyala.\n\nVelai: {summary}\n\n"
                   "Vera edhaavadhu help venumna sollunga."),
    },
    language.ENGLISH: {
        "emergency_yes": ("✅ {worker} has seen your emergency request and said OK.\n\n"
                          "Keep the main switch off and stay away from the board. "
                          "Please send your address and phone number here."),
        "emergency_no": ("❌ Sorry, {worker} cannot come right now.\n\n"
                         "Keep the main switch off and call another electrician immediately."),
        "price": "Labour quote: ₹{total} (parts extra, final price on site)\n",
        "job_yes": ("✅ {worker} said OK to your job!\n\nWork: {summary}\n{price}\n"
                    "Tell me which day and time suits you, and I will book it."),
        "job_no": ("❌ Sorry, {worker} cannot take this job right now.\n\nWork: {summary}\n\n"
                   "Tell me if you need help with anything else."),
    },
    language.TAMIL: {
        "emergency_yes": ("✅ {worker} உங்கள் அவசர கோரிக்கையைப் பார்த்து OK சொல்லிவிட்டார்.\n\n"
                          "மெயின் சுவிட்சை ஆஃப் செய்தே வையுங்கள், போர்டு பக்கம் போகாதீர்கள். "
                          "உங்கள் முகவரியையும் போன் நம்பரையும் இங்கே அனுப்புங்கள்."),
        "emergency_no": ("❌ மன்னிக்கவும், {worker} இப்போது வர முடியாது.\n\n"
                         "மெயின் சுவிட்சை ஆஃப் செய்தே வையுங்கள், வேறு எலக்ட்ரீஷியனை உடனே கூப்பிடுங்கள்."),
        "price": "வேலைக் கூலி: ₹{total} (பொருட்கள் தனி, இறுதி விலை நேரில் பார்த்த பிறகு)\n",
        "job_yes": ("✅ {worker} உங்கள் வேலைக்கு OK சொல்லிவிட்டார்!\n\nவேலை: {summary}\n{price}\n"
                    "எந்த நாள், எந்த நேரம் வர வேண்டும் என்று சொல்லுங்கள், புக் செய்கிறேன்."),
        "job_no": ("❌ மன்னிக்கவும், {worker} இந்த வேலையை இப்போது எடுக்க முடியாது.\n\nவேலை: {summary}\n\n"
                   "வேறு உதவி வேண்டுமென்றால் சொல்லுங்கள்."),
    },
    language.HINDI: {
        "emergency_yes": ("✅ {worker} ने आपका इमरजेंसी अनुरोध देखकर OK कहा है।\n\n"
                          "मेन स्विच बंद ही रखिए और बोर्ड से दूर रहिए। "
                          "अपना पता और फ़ोन नंबर यहाँ भेजिए।"),
        "emergency_no": ("❌ माफ़ कीजिए, {worker} अभी नहीं आ सकते।\n\n"
                         "मेन स्विच बंद ही रखिए और तुरंत किसी दूसरे इलेक्ट्रीशियन को बुलाइए।"),
        "price": "मज़दूरी: ₹{total} (सामान अलग, अंतिम कीमत काम की जगह देखने के बाद)\n",
        "job_yes": ("✅ {worker} ने आपके काम के लिए OK कहा है!\n\nकाम: {summary}\n{price}\n"
                    "किस दिन और किस समय आना है, बताइए, मैं बुक कर दूँगा।"),
        "job_no": ("❌ माफ़ कीजिए, {worker} यह काम अभी नहीं ले सकते।\n\nकाम: {summary}\n\n"
                   "कोई और मदद चाहिए तो बताइए।"),
    },
}


# For every trade except electricians, where a switch has nothing to do with the danger
_EMERGENCY = {
    language.TANGLISH: {
        "yes": "✅ {worker} unga emergency request-a paathu OK sollitaaru.\n\nPaadhukaappa irunga, problem irukka edathukku pakkam pogaadheenga. Unga address and phone number inga anuppunga.",
        "no": "❌ Sorry, {worker}-aala ippo vara mudiyala.\n\nPaadhukaappa irunga, vera aala udane koopidunga.",
    },
    language.ENGLISH: {
        "yes": "✅ {worker} has seen your emergency request and said OK.\n\nStay safe and keep away from the problem. Please send your address and phone number here.",
        "no": "❌ Sorry, {worker} cannot come right now.\n\nStay safe and call somebody else immediately.",
    },
    language.TAMIL: {
        "yes": "✅ {worker} உங்கள் அவசர கோரிக்கையைப் பார்த்து OK சொல்லிவிட்டார்.\n\nபாதுகாப்பாக இருங்கள், பிரச்சனை உள்ள இடத்திற்கு அருகில் போகாதீர்கள். உங்கள் முகவரியையும் போன் நம்பரையும் இங்கே அனுப்புங்கள்.",
        "no": "❌ மன்னிக்கவும், {worker} இப்போது வர முடியாது.\n\nபாதுகாப்பாக இருங்கள், வேறு ஒருவரை உடனே கூப்பிடுங்கள்.",
    },
    language.HINDI: {
        "yes": "✅ {worker} ने आपका इमरजेंसी अनुरोध देखकर OK कहा है।\n\nसुरक्षित रहिए और खराबी वाली जगह से दूर रहिए। अपना पता और फ़ोन नंबर यहाँ भेजिए।",
        "no": "❌ माफ़ कीजिए, {worker} अभी नहीं आ सकते।\n\nसुरक्षित रहिए और तुरंत किसी और को बुलाइए।",
    },
}


def customer_text(ticket: dict, answer: str, worker_name: str, lang: str = language.TANGLISH) -> str:
    if ticket["kind"] == "change":  # only for NO, see _change_booking()
        return bookings.asked_text(bookings.REFUSED, lang, worker_name, storage.get("calendar", ticket["change"]["job_id"]))
    texts = _CUSTOMER_TEXT[lang]
    kind = "emergency" if ticket["kind"] == "emergency" else "job"
    if kind == "emergency" and workers.trades(workers.current()) != ["Electrician"]:
        return _EMERGENCY[lang][answer].format(worker=worker_name)
    quote = ticket.get("quote")
    price = ""
    if quote:
        price = (texts["price"].format(total=quote["labour_total"]) if quote["labour_total"] is not None
                 else bookings.price_text({"items": quote["lines"], "labour_total": None}, lang).splitlines()[-1] + "\n")
    return texts[f"{kind}_{answer}"].format(worker=worker_name, summary=ticket["summary"], price=price)


def send_pending(call, worker_chat_id: str) -> int:
    """Send the worker every request that has not been sent yet. Returns how many were sent."""
    if not worker_chat_id:
        return 0
    sent = 0
    for ticket in storage.all_docs("worker_inbox"):
        # Without a kind: saved before this feature existed, or already sent, see worker_reply.save_message()
        if not ticket.get("kind") or ticket.get("sent") or not storage.claim("worker_inbox", ticket["id"], "sent"):
            continue
        rows = []
        if ticket["kind"] != "other":
            rows.append([{"text": "✅ YES", "callback_data": f"{YES}:{ticket['id']}"},
                         {"text": "❌ NO", "callback_data": f"{NO}:{ticket['id']}"}])
        if worker_reply.can_reach(ticket.get("customer_phone") or ""):
            rows.append([worker_reply.button(ticket["id"])])
        params = {"reply_markup": json.dumps({"inline_keyboard": rows})} if rows else {}
        try:
            call("sendMessage", chat_id=worker_chat_id, text=worker_text(ticket), **params)
            sent += 1
        except Exception as e:
            print("Worker request failed:", ticket["id"], type(e).__name__)
            if not _cannot_deliver(e):
                storage.release("worker_inbox", ticket["id"], "sent")
    return sent


def send_notices(call, worker_chat_id: str) -> int:
    """Tell the worker about cancelled and moved bookings (see bookings.py). Returns how many messages were sent."""
    if not worker_chat_id:
        return 0
    sent = 0
    for event in storage.all_docs("calendar"):
        notice = event.get("worker_notice")
        # Taking the notice off first: during a redeploy two servers run together, and only one may send it
        if not notice or not storage.change_if("calendar", event["id"], {"worker_notice": notice}, {}, ["worker_notice"]):
            continue
        try:
            call("sendMessage", chat_id=worker_chat_id, text=notice[-4000:])
            sent += 1
        except Exception as e:
            print("Worker notice failed:", event["id"], type(e).__name__)
            if not _cannot_deliver(e):
                _put_back(event["id"], notice)
    return sent


def _put_back(job_id: str, notice: str) -> None:
    for _ in range(3):
        newer = (storage.get("calendar", job_id) or {}).get("worker_notice")
        if storage.change_if("calendar", job_id, {"worker_notice": newer},
                             {"worker_notice": f"{notice}\n\n{newer}" if newer else notice}):
            return


def _save_on_customer(ticket: dict, message: str = "") -> None:
    """Put the worker's answer in the customer's memory, so the agent knows it in the next turn."""
    with customer_lock(ticket["customer_phone"]):
        record = storage.get("customers", ticket["customer_phone"])
        if not record:
            return
        for t in record["open_tickets"]:
            if t.get("id") == ticket["id"]:
                t.update(status=ticket["status"], answered_at=ticket.get("answered_at"))
        if message:
            CustomerMemory.add_turn(record, "assistant", message)
        storage.update("customers", record)


CHANGED, GONE = "changed", "gone"


def _still_there(ticket: dict) -> dict | None:
    """The booking that the customer wanted to change, if it is as it was then. Its time may have begun before the worker answered."""
    change = ticket["change"]
    event = storage.get("calendar", change["job_id"])
    same = event and event["status"] == "booked" and event["start"] == change["start"] and not storage.get("work_records", event["id"])
    return event if same else None


def _change_booking(ticket: dict) -> str:
    """The worker said YES: CHANGED, SLOT_NOT_FREE or GONE. The customer hears about the change with send_customer_notices()."""
    event, new = _still_there(ticket), ticket["change"]["new_start"]
    if not event:
        return GONE
    worker = workers.current()
    if worker_jobs.move(worker, event, new[:10], new[11:16], asked=True) if new else worker_jobs.reject(worker, event, asked=True):
        return CHANGED
    return bookings.SLOT_NOT_FREE if new and _still_there(ticket) else GONE


def _decide_change(call, ticket: dict, answer: str, worker_name: str) -> tuple[str, str]:
    """Like _decide(), for a request to move or cancel a booking. The ticket is claimed."""
    result = ""
    try:
        if answer == YES:
            result = _change_booking(ticket)
        elif not _still_there(ticket):
            result = GONE
        if result != CHANGED:
            message = ""
            if result != GONE:
                lang, event = language.of_customer(storage.get("customers", ticket["customer_phone"])), _still_there(ticket)
                message = (bookings.asked_text(result, lang, worker_name, event, ticket["change"]["new_start"]) if result
                           else customer_text(ticket, answer, worker_name, lang))
            delivered = True
            try:
                if message:
                    channels.deliver(lambda chat_id, text: call("sendMessage", chat_id=chat_id, text=text), ticket["customer_phone"], message)
            except Exception as e:
                if not _cannot_deliver(e):
                    raise
                delivered = False
    except Exception as e:
        print("Worker answer failed:", ticket["id"], type(e).__name__)
        storage.release("worker_inbox", ticket["id"], "answered")
        return "Oru chinna problem. Konjam neram kazhichu thirumba tap pannunga.", ""
    if result == CHANGED:
        message, note = "", "Booking " + ("maathitten" if ticket["change"]["new_start"] else "cancel pannitten") + ", customer-ku solren."
    elif result == GONE:
        note = "Indha booking idhukkulla maariduchu, so naan edhuvum maathala."
    else:
        note = "Andha neram ippo free illa, so edhuvum maathala. " if result else "Booking appadiye irukku. "
        note += "Customer-ku sollitten." if delivered else "Aana customer-ku message poga mudiyala."
    # "closed": the AI must not read a YES or NO where nothing came of it
    ticket.update(answered=True, status="closed" if result in (GONE, bookings.SLOT_NOT_FREE) else STATUS[answer])
    if ticket["status"] != "closed":
        ticket["answered_at"] = datetime.now(_TZ).isoformat(timespec="seconds")
    try:
        storage.update("worker_inbox", ticket)
        _save_on_customer(ticket, message if result == CHANGED or delivered else "")
    except Exception as e:  # the booking is changed or the customer knows the answer, so never do it twice
        print("Saving the answer failed:", type(e).__name__)
    label = "✅ YES" if answer == YES else "❌ NO"
    return f"{label}. {note}", f"{worker_text(ticket)}\n\n{label} nu sonneenga. {note}"


_TAKEN = {
    language.TANGLISH: "Aana {when} ippo free-a illa. Vera naal illa neram select pannunga, book pannidaren.",
    language.ENGLISH: "But {when} is not free any more. Please choose another day or time, and I will book it.",
    language.TAMIL: "ஆனால் {when} இப்போது காலியாக இல்லை. வேறு நாள் அல்லது நேரத்தைத் தேர்ந்தெடுங்கள், புக் செய்கிறேன்.",
    language.HINDI: "लेकिन {when} अब खाली नहीं है। कोई और दिन या समय चुनिए, मैं बुक कर दूँगा।",
}


def _book(ticket: dict) -> dict | None:
    """After YES: the booking that the customer had put together on the website. None when its time is gone.
    Tapping again after a problem finds the booking that was already made."""
    b, customer, worker = ticket["booking"], ticket["customer_phone"], workers.current()
    with customer_lock(customer):
        record = storage.get("customers", customer)
        if not record:
            return None
        made = next((e for e in bookings.upcoming(customer) if e["start"][:16] == _start(b) and e["service"] == b["service"]), None)
        if not made:
            result = calendar_tool.book(worker, customer, b["date"], b["start_time"], b["duration_hours"], b["service"], b["address"], b["details"], b["quote"])
            if not result.get("booked"):
                return None
            made = storage.get("calendar", result["job_id"])
        if made["id"] not in {j["job_id"] for j in record["jobs"]}:
            record["jobs"].append({"job_id": made["id"], "date": b["date"], "time": b["start_time"], "service": b["service"],
                                   "address": b["address"], "status": "booked"})
            record["address"] = b["address"]
            for t in record["open_tickets"]:
                if t.get("id") == ticket["id"]:
                    t["used"] = True  # this YES was for this booking, so the next one is asked again
            storage.update("customers", record)
    return made


def _tell(call, ticket: dict, message: str, event: dict | None, lang: str) -> None:
    """event: the new booking. On the website it is shown as a ticket with its buttons."""
    if event and channels.of(ticket["customer_phone"]) == channels.WEB:
        web_chat.reply(ticket["customer_phone"], message, ticket_buttons(event["id"], lang), kind="slip")
    else:
        channels.deliver(lambda chat_id, text: call("sendMessage", chat_id=chat_id, text=text), ticket["customer_phone"], message)


def _decide(call, ticket_id: str, answer: str, worker_name: str) -> tuple[str, str]:
    """Returns (short note for the worker, new text for the request message or '' to leave it as it is)."""
    ticket = storage.get("worker_inbox", ticket_id)
    if not ticket or answer not in STATUS:
        return "Indha request kedaikala.", ""
    if ticket.get("replaced"):
        return "Customer idhukku apram vera maadhiri kettaanga. Pudhu message-la answer pannunga.", ""
    if not storage.claim("worker_inbox", ticket_id, "answered"):
        return "Idhukku already answer pannitteenga.", ""
    if ticket["kind"] == "change":
        return _decide_change(call, ticket, answer, worker_name)
    try:
        # "answered" is repeated here because this ticket was read before the claim
        ticket.update(answered=True, status=STATUS[answer],
                      answered_at=datetime.now(_TZ).isoformat(timespec="seconds"))
        storage.update("worker_inbox", ticket)
        _save_on_customer(ticket)
        lang = language.of_customer(storage.get("customers", ticket["customer_phone"]))
        event = _book(ticket) if answer == YES and ticket.get("booking") else None
        if event:
            message = bookings.text(bookings.BOOKED, lang, worker_name, event)
        else:
            message = customer_text(ticket, answer, worker_name, lang)
            if answer == YES and ticket.get("booking"):
                message = message.rpartition("\n\n")[0] + "\n\n" + _TAKEN[lang].format(when=bookings.when(_start(ticket["booking"]), lang))
        delivered = True
        try:
            _tell(call, ticket, message, event, lang)
        except Exception as e:
            if not _cannot_deliver(e):
                raise
            delivered = False
    except Exception as e:
        # Network or database problem: keep the buttons, so the worker can tap again
        print("Worker answer failed:", ticket_id, type(e).__name__)
        storage.release("worker_inbox", ticket_id, "answered")
        return "Customer-ku message pogala. Konjam neram kazhichu thirumba tap pannunga.", ""

    if delivered:
        try:
            _save_on_customer(ticket, message)
        except Exception as e:  # the customer already has the message, so never send it twice
            print("Saving the answer in the chat failed:", type(e).__name__)
    label = "✅ YES" if answer == YES else "❌ NO"
    note = "Customer-ku sollitten." if delivered else "Aana customer-ku message poga mudiyala."
    if event:
        note = f"Book pannitten, Job ID: {event['id']}. {note}"
    elif answer == YES and ticket.get("booking"):
        note = f"Aana andha neram ippo free illa, so book aagala. {note}"
    return f"{label}. {note}", f"{worker_text(ticket)}\n\n{label} nu sonneenga. {note}"


def handle_tap(call, query: dict, worker_chat_id: str, worker_name: str) -> None:
    """Handle one tap on a YES / NO button."""
    message = query.get("message") or {}
    chat_id = str((message.get("chat") or {}).get("id") or "")
    # The account that tapped, not only the chat: in a group anyone could tap
    user_id = str((query.get("from") or {}).get("id") or "")
    new_text = ""
    if not worker_chat_id or user_id != worker_chat_id or chat_id != worker_chat_id:
        note = "Worker mattum dhaan answer panna mudiyum."
    else:
        answer, _, ticket_id = (query.get("data") or "").partition(":")
        note, new_text = _decide(call, ticket_id, answer, worker_name)
    # Both calls only update the worker's screen. Telegram refuses the first one for an old tap.
    for method, params in (
        ("answerCallbackQuery", {"callback_query_id": query["id"], "text": note}),
        ("editMessageText", {"chat_id": chat_id, "message_id": message.get("message_id"), "text": new_text}),
    ):
        if method == "editMessageText" and not new_text:
            continue
        try:
            call(method, **params)
        except Exception as e:
            print(method, "failed:", type(e).__name__)
