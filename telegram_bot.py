"""Saatchi Telegram Bot: Text, Tamil Voice, Booking Alert, Verified Record, PDF Invoice + UPI QR, Ratings."""
import json
import os
import threading
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from google import genai
from google.genai import types

from app import address_check, alerts, approvals, backup, bookings, channels, cleanup, consent, contact_check, language, language_menu, limits, reminders, routing, same_service, signup, storage, translate, web_code, work_entry, worker_day, worker_jobs, worker_only, worker_reply, workers
from app.agent import SaatchiAgent, not_finished_text  # also loads .env
from app.post_job import (
    create_work_record,
    done_text,
    handle_customer_post_job_reply,
    load_records,
    mark_paid,
    set_test,
    unpaid_records,
)

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
WORKER_CHAT_ID = os.getenv("WORKER_CHAT_ID", "").strip()

PROBLEM, VOICE = "problem", "voice"
_TEXTS = {
    language.ENGLISH: {
        PROBLEM: "Sorry, a small problem. Please try again.",
        VOICE: "I could not hear the voice note clearly. Could you send it again?",
    },
    language.TANGLISH: {
        PROBLEM: "Sorry, oru chinna problem. Thirumba try pannunga.",
        VOICE: "Voice note clear-a kekkala, konjam thirumba anuppureengala?",
    },
    language.TAMIL: {
        PROBLEM: "மன்னிக்கவும், ஒரு சிறிய பிரச்சனை. மீண்டும் முயற்சி செய்யுங்கள்.",
        VOICE: "வாய்ஸ் நோட் தெளிவாகக் கேட்கவில்லை, மீண்டும் அனுப்ப முடியுமா?",
    },
    language.HINDI: {
        PROBLEM: "माफ़ कीजिए, एक छोटी समस्या हुई। कृपया फिर से कोशिश कीजिए।",
        VOICE: "वॉइस नोट साफ़ सुनाई नहीं दिया। क्या आप फिर से भेज सकते हैं?",
    },
}


def worker_chat() -> str:
    """The Telegram account of the worker the code is acting for."""
    return workers.chat_id(WORKER_CHAT_ID)


def lang_of(chat_id, text: str = "") -> str:
    """The language for an error message, also when the database is the thing that does not work."""
    try:
        if str(chat_id) == worker_chat():
            return workers.language_of_worker()
        return language.of_customer(storage.get("customers", channels.from_address(chat_id)), text)
    except Exception:
        return language.detect(text) or language.ENGLISH


def error_text(kind: str, chat_id, text: str = "") -> str:
    return _TEXTS[lang_of(chat_id, text)][kind]


def call(method: str, **params) -> dict:
    return _post(method, **routing.prepare(method, params, WORKER_CHAT_ID))


def _post(method: str, **params) -> dict:
    url = "https://api.telegram.org/bot" + TOKEN + "/" + method
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(url, data=data, timeout=60) as resp:
        return json.load(resp)


def send_text(chat_id, text: str, buttons: str = "") -> None:
    call("sendMessage", chat_id=chat_id, text=text, **({"reply_markup": buttons} if buttons else {}))


def admin_chat() -> str:
    return signup.admin(WORKER_CHAT_ID)


def tell_admin(text: str) -> None:
    """For alerts.py. Not through call(): an alert belongs to no worker."""
    if not admin_chat() or not _post("sendMessage", chat_id=admin_chat(), text=text[:4000]).get("ok"):
        raise RuntimeError("the admin was not reached")


def send_backup() -> bool:
    return backup.send_now(send_file, admin_chat())


cleanup.send_backup = send_backup


def send_pdf(chat_id: str | int, pdf_path: Path, caption: str = "") -> dict:
    """Send generated PDF invoice directly on Telegram."""
    return send_file(chat_id, pdf_path.name, pdf_path.read_bytes(), "application/pdf", caption)


def send_file(chat_id: str | int, name: str, content: bytes, mime_type: str, caption: str = "") -> dict:
    url = "https://api.telegram.org/bot" + TOKEN + "/sendDocument"
    boundary = uuid.uuid4().hex
    lines = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n".encode(),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption}\r\n".encode(),
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; "
            f"filename=\"{name}\"\r\nContent-Type: {mime_type}\r\n\r\n"
        ).encode(),
        content,
        f"\r\n--{boundary}--\r\n".encode(),
    ]
    body = b"".join(lines)
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def transcribe_voice(client: genai.Client, file_id: str, mime_type: str) -> str:
    file_info = call("getFile", file_id=file_id)["result"]
    file_url = "https://api.telegram.org/bot" + TOKEN + "/" + file_info["file_path"]
    with urllib.request.urlopen(file_url, timeout=60) as resp:
        audio_bytes = resp.read()
    return transcribe(client, audio_bytes, mime_type)


def transcribe(client: genai.Client, audio_bytes: bytes, mime_type: str) -> str:
    prompt = (
        "Transcribe this voice note accurately in Tamil, English, Tanglish or Hindi "
        "exactly as spoken, or in the language they speak when it is another one. Output only the spoken words."
    )
    limits.model.telegram()
    res = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=[prompt, types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)],
    )
    return (res.text or "").strip()


def booked_alert(customer_msg: str, job_ids: list[str]) -> str:
    """In the worker's language: written from the calendar, not from the reply in the customer's language."""
    lines = ["🔔 NEW JOB BOOKED (Saatchi Alert)", "", f"{workers.say('Customer sonnadhu', 'The customer wrote')}: {customer_msg[:1000]}"]
    for job_id in job_ids:
        event = storage.get("calendar", job_id)
        customer = storage.get("customers", event["phone"]) or {}
        name = customer.get("name") or "Customer"
        lines += ["", f"Customer: {name}", f"{workers.say('Velai', 'Work')}: {event['service']}", f"{workers.say('Neram', 'Time')}: {bookings.when(event['start'])}",
                  f"Address: {event['address']}", f"Job ID: {job_id}"]
        contact = contact_check.worker_line(customer)
        if contact:
            lines.append(contact)
        price = bookings.price_text(event, workers.language_of_worker())
        if price:
            lines.append(price)
        if event.get("details"):
            lines.append(f"Note: {event['details'][:500]}")
    return "\n".join(lines)[:4000]


def notify_worker(customer_msg: str, job_ids: list[str]):
    if not worker_chat():
        return
    try:
        alert = booked_alert(customer_msg, job_ids)
        send_text(worker_chat(), alert, worker_jobs.keyboard([e for e in map(worker_jobs.open_job, job_ids) if e]))
        print("Worker alert sent!")
    except Exception as e:
        print("Worker alert failed:", type(e).__name__)


def pass_to_worker(name: str, sender: str, message: str, customer_id: str) -> bool:
    """A customer's message that the AI could not answer. True only when Telegram accepted it."""
    if not TOKEN or not worker_chat():
        return False
    lines = [workers.say("📩 BOT-AALA BADHIL SOLLA MUDIYALA", "📩 THE BOT COULD NOT ANSWER"), "",
             f"Customer: {name or sender or workers.say('Pudhu customer', 'New customer')}"]
    if name and sender:
        lines.append(f"Contact: {sender}")
    translated = translate.for_worker(message).text
    buttons, hint = {}, workers.say("Neenga customer-kitta neradiya pesunga.", "Please talk to the customer yourself.")
    if worker_reply.can_reach(customer_id):
        try:
            button = worker_reply.button(worker_reply.save_message(customer_id, name, sender, message, translated))
            buttons, hint = {"reply_markup": json.dumps({"inline_keyboard": [[button]]})}, workers.say("Badhil anuppa Reply tap pannunga.", "Tap Reply to answer.")
        except Exception as e:  # database not reachable: the message still goes to the worker, without the button
            print("Saving the passed message failed:", type(e).__name__)
    if translated:
        lines += ["", f"{worker_reply.translation_label()}: {translated}"]
    lines += ["", f"Message: {message[:3000]}", "", hint]
    try:
        return bool(call("sendMessage", chat_id=worker_chat(), text="\n".join(lines), **buttons).get("ok"))
    except Exception as e:
        print("Passing the message to the worker failed:", type(e).__name__)
        return False


def pass_voice_to_worker(chat_id, message: dict) -> bool:
    """A voice note that could not be turned into text. True only when the worker got the note and who sent it."""
    if not worker_chat() or str(chat_id) == worker_chat():
        return False
    try:
        if not call("forwardMessage", chat_id=worker_chat(), from_chat_id=chat_id, message_id=message["message_id"]).get("ok"):
            return False
    except Exception as e:
        print("Passing the voice note to the worker failed:", type(e).__name__)
        return False
    try:
        name = (storage.get("customers", f"+{chat_id}") or {}).get("name") or ""
    except Exception:
        name = ""
    return pass_to_worker(name, sender_of(message.get("from") or {}), workers.say("(voice note, mela irukku)", "(voice note, see above)"), f"+{chat_id}")


def with_sample_note(agent: SaatchiAgent, chat_id, reply: str) -> str:
    """A booking with the sample worker looks real, so the confirmation says that nobody comes."""
    note = consent.sample_note(lang_of(chat_id)) if agent.new_jobs else ""
    return f"{reply}\n\n{note}" if note else reply


def ask_consent(chat_id, message: dict) -> bool:
    """True when this customer has not agreed yet: then they are asked, and the message waits."""
    customer = f"+{chat_id}"
    if str(chat_id) == worker_chat() or not consent.needed(customer):
        return False
    consent.hold(customer, message)
    text, buttons = consent.question(lang_of(chat_id, message.get("text") or ""))
    call("sendMessage", chat_id=chat_id, text=text, reply_markup=buttons)
    return True


def handle_consent_tap(agent: SaatchiAgent, gemini_client, query: dict) -> None:
    chat_id = query["message"]["chat"]["id"]
    yes, customer = query["data"] == consent.YES, f"+{chat_id}"
    if yes:
        consent.give(customer)
    held = consent.take_held(customer)
    lang = lang_of(chat_id, " ".join(m.get("text") or "" for m in held))
    words = consent.TEXTS[lang]
    try:
        call("answerCallbackQuery", callback_query_id=query["id"])
        # Without the buttons, and with what they answered
        call("editMessageText", chat_id=chat_id, message_id=query["message"].get("message_id"), disable_web_page_preview="true",
             text=f"{consent.question(lang)[0]}\n\n{'✅ ' + words['yes'] if yes else '❌ ' + words['no']}")
    except Exception as e:  # Telegram refuses this for an old tap
        print("Closing the question failed:", type(e).__name__)
    if not yes or not held:
        call("sendMessage", chat_id=chat_id, text=words["again" if yes else "refused"])
        return
    for message in held:
        handle_update(agent, gemini_client, {"message": message})


def handle_booking_tap(agent: SaatchiAgent, query: dict) -> None:
    """The customer is the chat the buttons were sent to, never something in the button."""
    check = address_check if address_check.parse_tap(query) else same_service
    answer, check_id = check.parse_tap(query)
    chat_id = query["message"]["chat"]["id"]
    try:
        open_question, reply = agent.booking_tap(f"+{chat_id}", check, answer, check_id)
    except Exception as e:  # e.g. database not reachable: the buttons stay, so they can tap again
        print("Booking answer failed:", type(e).__name__)
        open_question, reply = False, error_text(PROBLEM, chat_id)
    try:
        call("answerCallbackQuery", callback_query_id=query["id"], text="" if open_question else reply)
    except Exception as e:  # Telegram refuses this for an old tap
        print("answerCallbackQuery failed:", type(e).__name__)
    if open_question:
        try:
            call("sendMessage", chat_id=chat_id, text=with_sample_note(agent, chat_id, reply), **({"reply_markup": agent.buttons} if agent.buttons else {}))
        finally:
            if agent.new_jobs:  # the worker must know, also when the customer's message failed
                notify_worker(check.TEXTS[workers.language_of_worker()][answer], agent.new_jobs)


def sender_of(user: dict) -> str:
    """'Meena R (@meena)', from the Telegram account."""
    name = " ".join(n for n in (user.get("first_name"), user.get("last_name")) if n)
    return " ".join(p for p in (name, f"(@{user['username']})" if user.get("username") else "") if p)


def handle_paid(chat_id: str, job_id: str, worker_name: str) -> None:
    """The worker confirms a payment: PAID JOB-XXXX, or only PAID when one job is unpaid."""
    unpaid = unpaid_records()
    if not job_id and len(unpaid) == 1:
        job_id = unpaid[0]["job_id"]
    rec = mark_paid(job_id) if job_id else None
    if not rec:
        note = (workers.say(f"{job_id}-ku pending payment illa.", f"There is no open payment for {job_id}.") if job_id
                else workers.say("Endha job nu sollunga.", "Please say which job."))
        jobs = "\n".join(f"  • PAID {r['job_id']} ({r['customer_name']}, {workers.money_short(r['amount'])})" for r in unpaid)
        call("sendMessage", chat_id=chat_id, text=f"{note}\n\nPending payments:\n{jobs or workers.say('  Edhuvum illa', '  None')}")
        return
    customer_id = channels.from_address(rec["customer_chat_id"])
    amount = workers.money_short(rec["amount"])
    note = workers.say(f"✅ {rec['job_id']} {amount} PAID nu save aagiduchu.", f"✅ {rec['job_id']} {amount} is saved as PAID.")
    try:
        channels.deliver(send_text, customer_id, worker_only.customer_text(
            "received", storage.get("customers", customer_id), worker_name,
            job_id=rec["job_id"], amount=amount))
    except Exception as e:
        print("Customer message failed:", type(e).__name__)
        note += workers.say(" Aana customer-ku message poga mudiyala.", " But my message did not reach the customer.")
    call("sendMessage", chat_id=chat_id, text=note)


def customer_paid(chat_id: str, job_id: str, worker_name: str) -> str:
    """A customer says they paid. Nothing is marked as paid: the worker is asked to check it.
    Returns the answer for the customer, '' when they have nothing to pay. Also used by the website."""
    mine = [r for r in unpaid_records(chat_id) if not job_id or r["job_id"] == job_id]
    if not mine or not worker_chat():
        return ""
    rec = mine[-1]
    amount = workers.money_short(rec["amount"])
    if storage.claim("work_records", rec["job_id"], "customer_says_paid"):  # tell the worker only once
        try:
            call("sendMessage", chat_id=worker_chat(), text=workers.say(
                f"💰 {rec['customer_name']} {rec['job_id']}-ku {amount} pay pannitten nu solraanga.\n\n"
                f"UPI / cash check pannitu, vandhirundha idha anuppunga:\nPAID {rec['job_id']}",
                f"💰 {rec['customer_name']} says they have paid {amount} for {rec['job_id']}.\n\n"
                f"Please check, and if the money has arrived, send:\nPAID {rec['job_id']}"))
        except Exception:
            storage.release("work_records", rec["job_id"], "customer_says_paid")
            raise
    return worker_only.customer_text("told_worker", storage.get("customers", channels.from_address(chat_id)), worker_name,
                                     job_id=rec["job_id"], amount=amount)


def handle_command(chat_id: str, user_id: str, text: str, worker_name: str, sent_at: datetime | None = None) -> bool:
    """Every worker-only command comes through here. Returns False when the text is not a command."""
    # "naalaiku leave". From a customer it is normal conversation
    if (worker_only.is_worker(user_id, chat_id, worker_chat())
            and worker_day.handle_message(call, chat_id, text, sent_at)):
        return True
    is_paid, job_id = worker_only.parse_paid(text)
    is_command = worker_only.command_name(text) in worker_only.COMMANDS
    if not is_paid and not is_command:
        return False
    if worker_only.is_worker(user_id, chat_id, worker_chat()):
        if is_paid:
            handle_paid(chat_id, job_id, worker_name)
            return True
        return handle_worker_command(chat_id, text)
    if is_paid:
        answer = customer_paid(chat_id, job_id, worker_name)
        if answer:
            call("sendMessage", chat_id=chat_id, text=answer)
            return True
        if not is_command and not job_id:
            return False  # just the word "paid", with no payment pending: normal conversation
    call("sendMessage", chat_id=chat_id, text=worker_only.customer_text(
        "refused", storage.get("customers", f"+{chat_id}"), worker_name))
    return True


def handle_worker_command(chat_id: str, text: str) -> bool:
    """/done JOB-XXXX 700 notes, /notdone JOB-XXXX, /testjob JOB-XXXX, /reject JOB-XXXX or /summary. Only handle_command() may call this, after checking the account."""
    parts = text.strip().split()
    cmd = worker_only.command_name(text)

    if cmd == "/summary":
        records = load_records()
        unpaid = [r for r in records if r.get("verified_at") and not r.get("paid")]
        completed = [r for r in records if r.get("paid")]
        msg = (
            "📋 SAATCHI WORKER SUMMARY\n\n"
            f"✅ Paid & Closed Jobs: {len(completed)}\n"
            f"⏳ Pending Payments: {len(unpaid)}\n"
        )
        for r in unpaid:
            msg += f"  • {r['job_id']} ({r['customer_name']}): {workers.money_short(r['amount'])}\n"
        inquiries = worker_day.inquiries_text(datetime.now(timezone.utc).astimezone(workers.tz()), chat_id)
        if inquiries:
            msg = f"{msg}\n{inquiries}"[:4000]
        call("sendMessage", chat_id=chat_id, text=msg)
        return True

    if cmd == "/reject":
        worker_jobs.handle_command(call, chat_id, text, workers.current())
        return True

    if cmd == "/testjob":
        job_id, undo = (parts[1].upper() if len(parts) > 1 else ""), parts[2:3] == ["undo"]
        if workers.current_id() != workers.RAVI:  # a real worker could hide a bad rating with it
            reply = workers.say("Idhu sample worker-ku mattum dhaan.", "This is only for the sample worker.")
        elif not job_id or (len(parts) > 2 and not undo):
            reply = "Format: /testjob JOB-4E094E\nThirumba real job-aa maatha: /testjob JOB-4E094E undo"
        elif not set_test(job_id, not undo):
            reply = f"{job_id}-ku mudinja velai record edhuvum illa."
        elif undo:
            reply = f"✅ {job_id} ippo real job. Profile-la kanakkula varum."
        else:
            reply = f"✅ {job_id} test job nu mark pannitten. Profile-la kanakkula varaadhu, edhuvum delete aagala."
        call("sendMessage", chat_id=chat_id, text=reply)
        return True

    if cmd == "/notdone":
        reply = (worker_day.close_not_done(parts[1], " ".join(parts[2:])) if len(parts) > 1
                 else "Format: /notdone JOB-4E094E")
        call("sendMessage", chat_id=chat_id, text=reply)
        return True

    if cmd == "/done":
        if len(parts) < 3 or not parts[2].isdigit():
            call(
                "sendMessage",
                chat_id=chat_id,
                text="Format: /done JOB-4E094E 700 2 switch board replaced",
            )
            return True
        job_id = parts[1].upper()
        amount = int(parts[2])
        notes = " ".join(parts[3:]) if len(parts) > 3 else "Work completed"
        finish_job(chat_id, job_id, amount, notes)
        return True

    return False


def finish_job(chat_id, job_id: str, amount: int, notes: str) -> None:
    """Save the finished work and ask the customer to confirm it. For /done and work_entry.py."""
    rec, status = create_work_record(job_id, amount, notes, worker_chat=str(chat_id))
    if not rec:
        call("sendMessage", chat_id=chat_id, text=status)
        return
    try:
        channels.deliver(send_text, channels.from_address(rec["customer_chat_id"]), done_text(rec))
    except Exception as e:
        print("Customer message failed:", type(e).__name__)
        call("sendMessage", chat_id=chat_id, text=workers.say(f"{job_id} save aagiduchu, aana customer-ku message poga mudiyala.", f"{job_id} is saved, but my message did not reach the customer."))
        return
    if rec.get("own"):
        call("sendMessage", chat_id=chat_id, text=workers.say(f"{job_id} neengale book pannadhu, so unga page-la job, rating kanakkula varaadhu.", f"You booked {job_id} yourself, so your page does not count the job or its rating."))
    else:
        call("sendMessage", chat_id=chat_id, text=f"📩 Verification request sent to customer for {job_id}.")


def send_waiting() -> None:
    """Requests and notices that the current worker and their customers have not got yet."""
    try:
        worker_jobs.send_customer_notices(call, worker_chat())
    except Exception as e:
        print("Customer notices failed:", type(e).__name__)
    approvals.send_pending(call, worker_chat())
    approvals.send_notices(call, worker_chat())


def handle_update(agent: SaatchiAgent, gemini_client, update: dict) -> None:
    """One message or one tap. Decides whose data it may use, see routing.py."""
    if update.get("callback_query"):
        query = update["callback_query"]
        try:
            handle_tap(agent, query, gemini_client)
        except Exception as e:
            print("Button error:", type(e).__name__)
        return
    message = update.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    if not chat_id:
        return

    text = message.get("text")
    voice = message.get("voice") or message.get("audio")

    if voice and not text:
        try:
            if voice_needs_consent(chat_id, message):  # before the AI model hears it
                return
        except Exception as e:
            print("Consent check failed:", type(e).__name__)
            voice_not_heard(agent, chat_id, message)
            return
        try:
            mime = voice.get("mime_type", "audio/ogg")
            text = transcribe_voice(gemini_client, voice["file_id"], mime)
        except Exception as e:
            print("Voice error:", type(e).__name__)
            voice_not_heard(agent, chat_id, message)
            return

    if not text:
        if message.get("contact"):
            handle_contact(agent, chat_id, message)
        return

    user = message.get("from") or {}
    try:
        if signup.handle_message(call, chat_id, user.get("id"), text, sender_of(user), WORKER_CHAT_ID, ask_model(gemini_client)):
            return
        if cleanup.handle_message(call, chat_id, user.get("id"), text, admin_chat()):
            return
        worker_id = routing.link_target(text)
        if worker_id is not None:
            open_link(chat_id, worker_id)
            return
        if worker_only.command_name(text) == "/start" and signup.ask_role(call, chat_id, WORKER_CHAT_ID):
            return
        worker_id = routing.of_message(chat_id, WORKER_CHAT_ID, text)
        if not routing.is_open(worker_id):
            call("sendMessage", chat_id=chat_id, text=signup.CLOSED)
            return
    except Exception as e:
        print("Routing error:", type(e).__name__)
        try:
            call("sendMessage", chat_id=chat_id, text=error_text(PROBLEM, chat_id, text))
        except Exception as e2:
            print("Send failed:", type(e2).__name__)
        return
    with workers.acting_for(worker_id):
        handle_text(agent, message, chat_id, text, ask_model(gemini_client))


def handle_contact(agent: SaatchiAgent, chat_id, message: dict) -> None:
    """The customer tapped the button that sends their number, see contact_check.py."""
    contact, user = message["contact"], message.get("from") or {}
    # A forwarded contact can be an old one, with a number that belongs to somebody else today
    own = bool(user.get("id")) and contact.get("user_id") == user["id"] and not message.get("forward_origin") and not message.get("forward_date")
    phone = contact_check.shared(str(contact.get("phone_number") or ""), bool(user.get("id")) and contact.get("user_id") == user["id"])
    try:
        worker_id = routing.of_message(chat_id, WORKER_CHAT_ID)
        if not phone or signup.is_writing(chat_id) or not routing.is_open(worker_id):
            return
        with workers.acting_for(worker_id):
            if worker_only.is_worker(user.get("id"), chat_id, worker_chat()) and not routing.is_customer(chat_id) or ask_consent(chat_id, message):
                return
            # Telegram adds the account to a contact. Another one's number is taken too, e.g. of the person at home
            reply = agent.give_phone(f"+{chat_id}", sender_of(user).partition(" (@")[0], phone, own)
            jobs = agent.new_jobs
            try:
                call("sendMessage", chat_id=chat_id, text=with_sample_note(agent, chat_id, reply), reply_markup=agent.buttons)
            finally:
                if jobs:
                    notify_worker("(mobile number anuppinaanga)", jobs)
    except Exception as e:
        print("Saving the number failed:", type(e).__name__)
        call("sendMessage", chat_id=chat_id, text=error_text(PROBLEM, chat_id))


def voice_needs_consent(chat_id, message: dict) -> bool:
    if signup.is_writing(chat_id):
        return False
    worker_id = routing.of_message(chat_id, WORKER_CHAT_ID)
    if not routing.is_open(worker_id):
        return False
    with workers.acting_for(worker_id):
        return ask_consent(chat_id, message)


def open_link(chat_id, worker_id: str) -> None:
    """Somebody opened a worker's link: from now on they write to this worker, until they open another link."""
    try:
        found = routing.is_open(worker_id)
    except ValueError:
        found = False
    if not found:
        call("sendMessage", chat_id=chat_id, text=signup.NO_LINK)
        return
    signup.pause(chat_id)
    routing.become_customer(chat_id, worker_id)
    with workers.acting_for(worker_id):
        language_menu.handle_message(call, str(chat_id), "/start", False, workers.current()["name"])


def voice_not_heard(agent: SaatchiAgent, chat_id, message: dict) -> None:
    passed = False
    try:
        worker_id = routing.of_message(chat_id, WORKER_CHAT_ID)
        if not signup.is_writing(chat_id) and routing.is_open(worker_id):
            with workers.acting_for(worker_id):
                passed = pass_voice_to_worker(chat_id, message)
                if passed:
                    call("sendMessage", chat_id=chat_id, text=not_finished_text(lang_of(chat_id), True, agent.worker["name"]))
                    return
    except Exception as e:
        print("Passing the voice note failed:", type(e).__name__)
        if passed:
            return
    call("sendMessage", chat_id=chat_id, text=error_text(VOICE, chat_id))


def ask_model(client):
    """For signup.py and work_entry.py: a question to the AI model, answered as JSON."""
    def ask(prompt: str) -> str:
        limits.model.telegram()
        res = client.models.generate_content(model=GEMINI_MODEL, contents=prompt, config=types.GenerateContentConfig(
            temperature=0, response_mime_type="application/json"))
        return res.text or ""
    return ask


def handle_tap(agent: SaatchiAgent, query: dict, gemini_client=None) -> None:
    user_id = (query.get("from") or {}).get("id")
    tap_chat = ((query.get("message") or {}).get("chat") or {}).get("id")
    if cleanup.is_tap(query):
        cleanup.handle_tap(call, query, admin_chat())
        return
    if signup.is_tap(query):
        target = signup.handle_tap(call, query, WORKER_CHAT_ID)
        if target:
            open_link(tap_chat, target)
        return
    worker_id = routing.split_tap(query)
    if not routing.is_open(worker_id):
        call("answerCallbackQuery", callback_query_id=query["id"], text=signup.CLOSED[:190])
        return
    if query["data"] == routing.TALK:
        call("answerCallbackQuery", callback_query_id=query["id"])
        open_link(tap_chat, worker_id)
        return
    with workers.acting_for(worker_id):
        from_worker = worker_only.is_worker(user_id, tap_chat, worker_chat())
        if from_worker and worker_reply.is_tap(query):  # the answer they write next must go nowhere else
            signup.pause(tap_chat)
            if routing.knows(tap_chat):
                routing.become_worker(tap_chat)
        if language_menu.is_tap(query):
            language_menu.handle_tap(call, query, from_worker and not routing.is_customer(tap_chat))
        elif consent.is_tap(query):
            handle_consent_tap(agent, gemini_client, query)
        elif address_check.parse_tap(query) or same_service.parse_tap(query):
            handle_booking_tap(agent, query)
        elif worker_day.is_leave_tap(query):
            worker_day.handle_tap(call, query, from_worker)
        elif worker_jobs.is_tap(query):
            worker_jobs.handle_tap(call, query, from_worker, agent.worker)
        elif work_entry.is_tap(query):
            work_entry.handle_tap(call, query, from_worker, finish_job)
        elif worker_reply.is_tap(query):
            worker_reply.handle_tap(call, query, from_worker, agent.worker["name"])
        else:
            approvals.handle_tap(call, query, worker_chat(), agent.worker["name"])


def handle_text(agent: SaatchiAgent, message: dict, chat_id, text: str, ask=None) -> None:
    """A text, or a voice note as text, for the worker the code is acting for."""
    try:
        user_id = str((message.get("from") or {}).get("id") or "")
        # "naalaiku" counts from when it was sent, also when the bot reads it after midnight
        sent_at = datetime.fromtimestamp(message["date"], timezone.utc) if message.get("date") else None
        # The worker's answer to a customer, after a tap on "Reply"
        if (worker_only.is_worker(user_id, chat_id, worker_chat())
                and worker_reply.handle_message(call, chat_id, text, sent_at)):
            return

        # /start and /language
        if language_menu.handle_message(call, str(chat_id), text, worker_only.is_worker(
                user_id, chat_id, worker_chat()) and not routing.is_customer(chat_id), agent.worker["name"]):
            return

        if worker_only.is_worker(user_id, chat_id, worker_chat()) \
                and not routing.is_customer(chat_id) and worker_only.command_name(text) not in worker_only.COMMANDS \
                and not worker_only.parse_paid(text)[0] and not worker_day.parse_leave(text, sent_at or datetime.now(timezone.utc)):
            # "Meena veetla velai mudinjadhu, 700 rupees"
            if work_entry.handle_message(call, chat_id, text, not message.get("text"), ask, sent_at):
                return
            if workers.current_id() != workers.RAVI:
                call("sendMessage", chat_id=chat_id, text=signup.worker_help(chat_id))
                return

        answer = cleanup.asked_by_customer(f"+{chat_id}", text)  # /deletemydata
        if answer:
            call("sendMessage", chat_id=chat_id, text=answer)
            return

        # 1. Worker-only commands (/done, /notdone, /summary, PAID, leave): customers are refused
        if handle_command(str(chat_id), user_id, text, agent.worker["name"], sent_at):
            return

        # 2. Check post-job customer steps (CONFIRM -> PDF+UPI, 1-5 -> Save)
        handled, post_reply, pdf_path = handle_customer_post_job_reply(str(chat_id), text)
        if handled:
            if pdf_path and pdf_path.exists():
                send_pdf(chat_id, pdf_path, caption=f"📄 {pdf_path.stem}")
            call("sendMessage", chat_id=chat_id, text=post_reply)
            return

        if ask_consent(chat_id, message if message.get("text") else {**message, "text": text}):
            return
        answer = web_code.asked(f"+{chat_id}", text, lang_of(chat_id))
        if answer:
            call("sendMessage", chat_id=chat_id, text=answer[0], **({"reply_markup": answer[1]} if answer[1] else {}))
            return
    except Exception as e:
        # e.g. database not reachable: tell the user and keep the bot running
        print("Command error:", type(e).__name__)
        try:
            call("sendMessage", chat_id=chat_id, text=error_text(PROBLEM, chat_id, text))
        except Exception as e2:
            print("Send failed:", type(e2).__name__)
        return

    # 3. Normal AI Agent conversation (Inquiry -> Quote -> Booking)
    try:
        reply = agent.handle_message(f"+{chat_id}", text, sender_of(message.get("from") or {}))
        buttons = {"reply_markup": agent.buttons} if agent.buttons else {}
    except Exception as e:
        print("Agent error:", type(e).__name__)
        reply, buttons = error_text(PROBLEM, chat_id, text), {}

    try:
        call("sendMessage", chat_id=chat_id, text=with_sample_note(agent, chat_id, reply), **buttons)
        if agent.new_jobs:  # not for every reply with a job ID: that may be a cancelled one
            notify_worker(text, agent.new_jobs)
    except Exception as e:
        print("Send failed:", type(e).__name__)


_reminders = None


def main():
    """main.py starts it again after an error, so the reminders must not be started twice."""
    global _reminders
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing in .env")
    agent = SaatchiAgent(pass_to_worker)
    gemini_client = genai.Client(api_key=GEMINI_KEY)
    print("Saatchi Telegram bot (Full W1-W10 Loop) is running. Press Ctrl+C to stop.")
    if not _reminders or not _reminders.is_alive():
        _reminders = threading.Thread(target=reminders.run_forever, args=(send_text, worker_chat), daemon=True)
        _reminders.start()
    offset = 0
    while True:
        try:
            updates = call("getUpdates", offset=offset, timeout=30,
                           allowed_updates='["message", "callback_query"]')["result"]
            alerts.beat(alerts.TELEGRAM)
        except Exception as e:
            print("Connection problem:", type(e).__name__, getattr(e, "code", ""))
            time.sleep(5)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            try:
                handle_update(agent, gemini_client, update)
            except Exception as e:  # e.g. the answer could not be sent: one person must never stop the bot for everybody
                print("Update failed:", type(e).__name__)

        # Runs at least every 30 seconds, so a request that could not be sent is tried again
        try:
            workers.for_each(send_waiting)
            signup.send_waiting(call, WORKER_CHAT_ID)
        except Exception as e:
            print("Worker requests check failed:", type(e).__name__)


if __name__ == "__main__":
    main()
