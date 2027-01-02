"""Booking reminders for customers and the worker: the evening before the job, and 1 hour before it.
The same loop sends the worker's morning summary (worker_day.py) and payment reminders (payments.py).

run_forever() checks the calendar every minute. On Render's free plan it also visits the public URL of
the app every 10 minutes, because Render stops a free service after 15 minutes without visitors.
"""
import os
import time
import urllib.request
from urllib.parse import quote
from datetime import datetime, time as clock, timedelta

from . import alerts, channels, contact_check, language, payments, storage, worker_day, worker_jobs, workers


CHECK_SECONDS = 60
KEEP_AWAKE_SECONDS = 10 * 60
# The "tomorrow" reminder goes out in this part of the evening, never late at night
EVENING_START, EVENING_END = clock(18, 0), clock(22, 0)

DAY_BEFORE, HOUR_BEFORE = "day_before_reminder", "hour_before_reminder"
WORKER_HOUR_BEFORE = "worker_hour_reminder"  # on the booking
WORKER_EVENING = "evening_sent"  # on the day of the jobs in worker_days: one message for all of them
FLAGS = [DAY_BEFORE, HOUR_BEFORE, WORKER_HOUR_BEFORE]  # start again when a booking gets a new time


def due_reminder(event: dict, now: datetime) -> str | None:
    """Which reminder this booking should get right now, if any."""
    if event.get("status") != "booked":
        return None
    start = datetime.fromisoformat(event["start"])
    if start - timedelta(hours=1) <= now < start:
        return HOUR_BEFORE
    evening = start.date() - timedelta(days=1)
    opens = datetime.combine(evening, EVENING_START, workers.tz())
    if opens <= now < datetime.combine(evening, EVENING_END, workers.tz()):
        # Someone who booked this same evening does not need to be told again
        booked_at = event.get("moved_at") or event.get("booked_at")
        if not booked_at or datetime.fromisoformat(booked_at) < opens:
            return DAY_BEFORE
    return None


_DETAILS = "\n\n{work}: {service}\n{place}: {address}\nJob ID: {job_id}"
_TEXTS = {
    language.TANGLISH: {
        DAY_BEFORE: "⏰ Reminder: unga booking naalaiku ({day}) {at}-ku irukku.",
        HOUR_BEFORE: "⏰ Reminder: unga booking innaiku {at}-ku irukku.",
        "work": "Velai", "place": "Address",
    },
    language.ENGLISH: {
        DAY_BEFORE: "⏰ Reminder: your booking is tomorrow ({day}) at {at}.",
        HOUR_BEFORE: "⏰ Reminder: your booking is today at {at}.",
        "work": "Work", "place": "Address",
    },
    language.TAMIL: {
        DAY_BEFORE: "⏰ நினைவூட்டல்: உங்கள் புக்கிங் நாளை, {day}, {at} மணிக்கு உள்ளது.",
        HOUR_BEFORE: "⏰ நினைவூட்டல்: உங்கள் புக்கிங் இன்று {at} மணிக்கு உள்ளது.",
        "work": "வேலை", "place": "முகவரி",
    },
    language.HINDI: {
        DAY_BEFORE: "⏰ रिमाइंडर: आपकी बुकिंग कल, {day}, {at} बजे है।",
        HOUR_BEFORE: "⏰ रिमाइंडर: आपकी बुकिंग आज {at} बजे है।",
        "work": "काम", "place": "पता",
    },
}


def reminder_text(event: dict, kind: str, lang: str = language.TANGLISH) -> str:
    start = datetime.fromisoformat(event["start"])
    texts = _TEXTS[lang]
    return (texts[kind].format(day=language.day_text(start, lang), at=start.strftime("%I:%M %p").lstrip("0"))
            + _DETAILS.format(work=texts["work"], place=texts["place"], service=event["service"],
                              address=event["address"], job_id=event["id"]))


def send_due(send, now: datetime | None = None) -> int:
    """Send every reminder that is due. send(chat_id, text) delivers one message. Returns how many were sent."""
    now = now or datetime.now(workers.tz())
    sent = 0
    for event in storage.all_docs("calendar"):
        try:
            kind = due_reminder(event, now)
            # Claim before sending: during a redeploy two servers run together, and only one may send
            if not kind or event.get(kind) or not storage.claim("calendar", event["id"], kind):
                continue
            # Read it again: the customer may have cancelled or moved it a moment ago
            event = storage.get("calendar", event["id"])
            if due_reminder(event, now) != kind:
                storage.release("calendar", event["id"], kind)
                continue
            try:
                lang = language.of_customer(storage.get("customers", event["phone"]))
                channels.deliver(send, event["phone"], reminder_text(event, kind, lang))
            except Exception as e:
                if not channels.cannot_deliver(e):
                    storage.release("calendar", event["id"], kind)
                raise
            sent += 1
            print("Reminder sent:", event["id"], kind)
        except Exception as e:
            print("Reminder failed:", event.get("id"), type(e).__name__)
    return sent


def _place(event: dict) -> str:
    """Address, with a link that opens it in Google Maps."""
    if not event["address"]:
        return workers.say("Address: illa", "Address: none")
    return f"Address: {event['address']}\nMap: https://www.google.com/maps/search/?api=1&query={quote(event['address'][:200])}"


def worker_text(event: dict) -> str:
    """For one job."""
    start = datetime.fromisoformat(event["start"])
    lines = [f"🕘 {start.strftime('%I:%M %p').lstrip('0')} - {event['service']}", f"Customer: {worker_jobs.name_of(event)}"]
    contact = contact_check.worker_line(storage.get("customers", event["phone"]))
    if contact:
        lines.append(contact)
    lines += [_place(event), f"Job ID: {event['id']}"]
    details = (event.get("details") or "").strip()
    if details and details != event["service"]:
        lines.append(f"Note: {details[:200]}")
    return "\n".join(lines)


def _send_once(collection: str, key: str, flag: str, send, *message) -> bool:
    """As in send_due(): claimed first, tried again after a network problem."""
    if not storage.claim(collection, key, flag):
        return False
    try:
        send(*message)
    except Exception as e:
        if not channels.cannot_deliver(e):
            storage.release(collection, key, flag)
        raise
    return True


def send_worker_due(send, worker_chat_id: str, now: datetime | None = None) -> int:
    """The worker's own reminders: tomorrow's jobs in one message in the evening, and each job 1 hour before it.
    send(chat_id, text, buttons). Returns how many were sent."""
    if not worker_chat_id:
        return 0
    now = now or datetime.now(workers.tz())
    jobs, sent = worker_jobs.to_come(now), 0
    due = [(e, due_reminder(e, now)) for e in jobs]
    for event, kind in due:
        if kind != HOUR_BEFORE or event.get(WORKER_HOUR_BEFORE):
            continue
        try:
            sent += _send_once("calendar", event["id"], WORKER_HOUR_BEFORE, send, worker_chat_id,
                               f"⏰ {workers.say('Adutha job', 'Your next job')}\n\n{worker_text(event)}", worker_jobs.keyboard([event]))
        except Exception as e:
            print("Worker reminder failed:", event["id"], type(e).__name__)
    if any(kind == DAY_BEFORE for _, kind in due):  # not for a job that was booked a moment ago
        tomorrow = now.date() + timedelta(days=1)
        key = tomorrow.isoformat()
        if not (storage.get("worker_days", key) or {}).get(WORKER_EVENING):
            listed = [e for e in jobs if e["date"] == key]
            storage.create("worker_days", {"date": key})
            text = workers.say(f"🌙 Naalaiku ({language.day_text(tomorrow)}) {len(listed)} job:", f"🌙 Tomorrow ({language.day_text(tomorrow)}), jobs: {len(listed)}") + "\n\n" + "\n\n".join(worker_text(e) for e in listed)
            sent += _send_once("worker_days", key, WORKER_EVENING, send, worker_chat_id, text[:4000], worker_jobs.keyboard(listed[:10]))
    return sent


def _keep_awake():
    url = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")  # set by Render itself
    if url:
        with urllib.request.urlopen(url + "/", timeout=30) as resp:
            resp.read()


def _check_one(send, worker_chat) -> None:
    """Reminders and morning summary of the current worker. send(chat_id, text, buttons='')"""
    try:
        send_due(send)
    except Exception as e:  # e.g. database not reachable: try again in a minute
        print("Reminder check failed:", type(e).__name__)
    try:
        send_worker_due(send, worker_chat())
    except Exception as e:
        print("Worker reminder check failed:", type(e).__name__)
    try:
        payments.send_due(send)
    except Exception as e:
        print("Payment reminder check failed:", type(e).__name__)
    try:
        worker_day.send_summary(send, worker_chat())
    except Exception as e:
        print("Morning summary failed:", type(e).__name__)


def run_forever(send, worker_chat):
    """worker_chat() gives the Telegram account of the worker the code is acting for."""
    last_visit = time.monotonic()
    while True:
        try:
            workers.for_each(lambda: _check_one(send, worker_chat))
        except Exception as e:
            print("Reading the workers failed:", type(e).__name__)
        alerts.beat(alerts.REMINDERS)
        if time.monotonic() - last_visit >= KEEP_AWAKE_SECONDS:
            last_visit = time.monotonic()
            try:
                _keep_awake()
            except Exception as e:
                print("Keep-awake visit failed:", type(e).__name__)
        time.sleep(CHECK_SECONDS)
