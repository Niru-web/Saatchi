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

from app import approvals, config, reminders, storage, worker_day, worker_only
from app.agent import SaatchiAgent  # also loads .env
from app.post_job import (
    create_work_record,
    handle_customer_post_job_reply,
    load_records,
    mark_paid,
    unpaid_records,
)

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
WORKER_CHAT_ID = os.getenv("WORKER_CHAT_ID", "").strip()


def call(method: str, **params) -> dict:
    url = "https://api.telegram.org/bot" + TOKEN + "/" + method
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(url, data=data, timeout=60) as resp:
        return json.load(resp)


def send_pdf(chat_id: str | int, pdf_path: Path, caption: str = "") -> dict:
    """Send generated PDF invoice directly on Telegram."""
    url = "https://api.telegram.org/bot" + TOKEN + "/sendDocument"
    boundary = uuid.uuid4().hex
    lines = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n".encode(),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption}\r\n".encode(),
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; "
            f"filename=\"{pdf_path.name}\"\r\nContent-Type: application/pdf\r\n\r\n"
        ).encode(),
        pdf_path.read_bytes(),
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

    prompt = (
        "Transcribe this voice note accurately in Tamil, English, or Tanglish "
        "exactly as spoken. Output only the spoken words."
    )
    res = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=[prompt, types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)],
    )
    return (res.text or "").strip()


def notify_worker(customer_msg: str, agent_reply: str):
    if not WORKER_CHAT_ID:
        return
    alert = (
        "🔔 NEW JOB BOOKED (Saatchi Alert)\n\n"
        f"Customer said: {customer_msg}\n\n"
        f"Details:\n{agent_reply}"
    )
    try:
        call("sendMessage", chat_id=WORKER_CHAT_ID, text=alert)
        print("Worker alert sent!")
    except Exception as e:
        print("Worker alert failed:", e)


def handle_paid(chat_id: str, job_id: str, worker_name: str) -> None:
    """The worker confirms a payment: PAID JOB-XXXX, or only PAID when one job is unpaid."""
    unpaid = unpaid_records()
    if not job_id and len(unpaid) == 1:
        job_id = unpaid[0]["job_id"]
    rec = mark_paid(job_id) if job_id else None
    if not rec:
        note = f"{job_id}-ku pending payment illa." if job_id else "Endha job nu sollunga."
        jobs = "\n".join(f"  • PAID {r['job_id']} ({r['customer_name']}, ₹{r['amount']})" for r in unpaid)
        call("sendMessage", chat_id=chat_id, text=f"{note}\n\nPending payments:\n{jobs or '  Edhuvum illa'}")
        return
    customer_id = str(rec["customer_chat_id"])
    note = f"✅ {rec['job_id']} ₹{rec['amount']} PAID nu save aagiduchu."
    try:
        call("sendMessage", chat_id=customer_id, text=worker_only.customer_text(
            "received", storage.get("customers", f"+{customer_id}"), worker_name,
            job_id=rec["job_id"], amount=rec["amount"]))
    except Exception as e:
        print("Customer message failed:", type(e).__name__)
        note += " Aana customer-ku message poga mudiyala."
    call("sendMessage", chat_id=chat_id, text=note)


def handle_customer_paid(chat_id: str, job_id: str, worker_name: str) -> bool:
    """A customer says they paid. Nothing is marked as paid: the worker is asked to check it."""
    mine = [r for r in unpaid_records(chat_id) if not job_id or r["job_id"] == job_id]
    if not mine or not WORKER_CHAT_ID:
        return False
    rec = mine[-1]
    if storage.claim("work_records", rec["job_id"], "customer_says_paid"):  # tell the worker only once
        try:
            call("sendMessage", chat_id=WORKER_CHAT_ID, text=(
                f"💰 {rec['customer_name']} {rec['job_id']}-ku ₹{rec['amount']} pay pannitten nu solraanga.\n\n"
                f"UPI / cash check pannitu, vandhirundha idha anuppunga:\nPAID {rec['job_id']}"))
        except Exception:
            storage.release("work_records", rec["job_id"], "customer_says_paid")
            raise
    call("sendMessage", chat_id=chat_id, text=worker_only.customer_text(
        "told_worker", storage.get("customers", f"+{chat_id}"), worker_name,
        job_id=rec["job_id"], amount=rec["amount"]))
    return True


def handle_command(chat_id: str, user_id: str, text: str, worker_name: str, sent_at: datetime | None = None) -> bool:
    """Every worker-only command comes through here. Returns False when the text is not a command."""
    # "naalaiku leave". From a customer it is normal conversation
    if (worker_only.is_worker(user_id, chat_id, WORKER_CHAT_ID)
            and worker_day.handle_message(call, chat_id, text, sent_at)):
        return True
    is_paid, job_id = worker_only.parse_paid(text)
    is_command = worker_only.command_name(text) in worker_only.COMMANDS
    if not is_paid and not is_command:
        return False
    if worker_only.is_worker(user_id, chat_id, WORKER_CHAT_ID):
        if is_paid:
            handle_paid(chat_id, job_id, worker_name)
            return True
        return handle_worker_command(chat_id, text)
    if is_paid:
        if handle_customer_paid(chat_id, job_id, worker_name):
            return True
        if not is_command and not job_id:
            return False  # just the word "paid", with no payment pending: normal conversation
    call("sendMessage", chat_id=chat_id, text=worker_only.customer_text(
        "refused", storage.get("customers", f"+{chat_id}"), worker_name))
    return True


def handle_worker_command(chat_id: str, text: str) -> bool:
    """/done JOB-XXXX 700 notes, /notdone JOB-XXXX or /summary. Only handle_command() may call this, after checking the account."""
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
            msg += f"  • {r['job_id']} ({r['customer_name']}): ₹{r['amount']}\n"
        call("sendMessage", chat_id=chat_id, text=msg)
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
        rec, status = create_work_record(job_id, amount, notes, fallback_chat_id=chat_id)
        if not rec:
            call("sendMessage", chat_id=chat_id, text=status)
            return True

        cust_msg = (
            f"🛠️ Work Completed Update ({rec['job_id']})\n\n"
            f"Service: {rec['service']}\n"
            f"Notes: {rec['notes']}\n"
            f"Total Amount: ₹{rec['amount']}\n\n"
            "Velai sariya mudinjidhu na **CONFIRM** nu reply pannunga. "
            f"Verified PDF invoice{' + UPI payment QR' if config.UPI_ID else ''} udane varum!"
        )
        try:
            call("sendMessage", chat_id=rec["customer_chat_id"], text=cust_msg)
        except Exception as e:
            print("Customer message failed:", e)
            call("sendMessage", chat_id=chat_id, text=f"{job_id} save aagiduchu, aana customer-ku message poga mudiyala.")
            return True
        if str(rec["customer_chat_id"]) != str(chat_id):
            call("sendMessage", chat_id=chat_id, text=f"📩 Verification request sent to customer for {job_id}.")
        return True

    return False


def main():
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing in .env")
    agent = SaatchiAgent()
    gemini_client = genai.Client(api_key=GEMINI_KEY)
    print("Saatchi Telegram bot (Full W1-W10 Loop) is running. Press Ctrl+C to stop.")
    threading.Thread(
        target=reminders.run_forever,
        args=(lambda chat_id, text: call("sendMessage", chat_id=chat_id, text=text), WORKER_CHAT_ID),
        daemon=True,
    ).start()
    offset = 0
    while True:
        try:
            updates = call("getUpdates", offset=offset, timeout=30,
                           allowed_updates='["message", "callback_query"]')["result"]
        except Exception as e:
            print("Connection problem:", e)
            time.sleep(5)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            if update.get("callback_query"):
                query = update["callback_query"]
                try:
                    if worker_day.is_leave_tap(query):
                        user_id = (query.get("from") or {}).get("id")
                        tap_chat = ((query.get("message") or {}).get("chat") or {}).get("id")
                        worker_day.handle_tap(call, query, worker_only.is_worker(user_id, tap_chat, WORKER_CHAT_ID))
                    else:
                        approvals.handle_tap(call, query, WORKER_CHAT_ID, agent.worker["name"])
                except Exception as e:
                    print("Button error:", type(e).__name__, e)
                continue
            message = update.get("message") or {}
            chat_id = (message.get("chat") or {}).get("id")
            if not chat_id:
                continue

            text = message.get("text")
            voice = message.get("voice") or message.get("audio")

            if voice and not text:
                try:
                    mime = voice.get("mime_type", "audio/ogg")
                    text = transcribe_voice(gemini_client, voice["file_id"], mime)
                    print("Voice:", text)
                except Exception as e:
                    print("Voice error:", e)
                    call("sendMessage", chat_id=chat_id, text="Voice note clear-a kekkala, konjam thirumba anuppureengala?")
                    continue
            elif text:
                print("Message:", text)

            if not text:
                continue

            try:
                # 1. Worker-only commands (/done, /notdone, /summary, PAID, leave): customers are refused
                user_id = str((message.get("from") or {}).get("id") or "")
                # "naalaiku" counts from when it was sent, also when the bot reads it after midnight
                sent_at = datetime.fromtimestamp(message["date"], timezone.utc) if message.get("date") else None
                if handle_command(str(chat_id), user_id, text, agent.worker["name"], sent_at):
                    continue

                # 2. Check post-job customer steps (CONFIRM -> PDF+UPI, 1-5 -> Save)
                handled, post_reply, pdf_path = handle_customer_post_job_reply(str(chat_id), text)
                if handled:
                    if pdf_path and pdf_path.exists():
                        send_pdf(chat_id, pdf_path, caption=f"Verified Invoice {pdf_path.stem}")
                    call("sendMessage", chat_id=chat_id, text=post_reply)
                    print("Saatchi (Post-Job):", post_reply)
                    continue
            except Exception as e:
                # e.g. database not reachable: tell the user and keep the bot running
                print("Command error:", type(e).__name__, e)
                try:
                    call("sendMessage", chat_id=chat_id, text="Sorry, a small problem. Please try again.")
                except Exception as e2:
                    print("Send failed:", e2)
                continue

            # 3. Normal AI Agent conversation (Inquiry -> Quote -> Booking)
            try:
                reply = agent.handle_message(f"+{chat_id}", text)
            except Exception as e:
                print("Agent error:", e)
                reply = "Sorry, a small problem. Please try again."

            try:
                call("sendMessage", chat_id=chat_id, text=reply)
                print("Saatchi:", reply)
                if agent.new_jobs:  # not for every reply with a job ID: that may be a cancelled one
                    notify_worker(text, reply)
            except Exception as e:
                print("Send failed:", e)

        # Runs at least every 30 seconds, so a request that could not be sent is tried again
        try:
            approvals.send_pending(call, WORKER_CHAT_ID)
            approvals.send_notices(call, WORKER_CHAT_ID)
        except Exception as e:
            print("Worker requests check failed:", type(e).__name__)


if __name__ == "__main__":
    main()
