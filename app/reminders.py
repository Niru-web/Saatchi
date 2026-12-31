"""Booking reminders for customers: the evening before the job, and 1 hour before it.
The same loop sends the worker's morning summary (worker_day.py).

run_forever() checks the calendar every minute. On Render's free plan it also visits the public URL of
the app every 10 minutes, because Render stops a free service after 15 minutes without visitors.
"""
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, time as clock, timedelta
from zoneinfo import ZoneInfo

from . import config, storage, worker_day

_TZ = ZoneInfo(config.TIMEZONE)

CHECK_SECONDS = 60
KEEP_AWAKE_SECONDS = 10 * 60
# The "tomorrow" reminder goes out in this part of the evening, never late at night
EVENING_START, EVENING_END = clock(18, 0), clock(22, 0)

DAY_BEFORE, HOUR_BEFORE = "day_before_reminder", "hour_before_reminder"


def due_reminder(event: dict, now: datetime) -> str | None:
    """Which reminder this booking should get right now, if any."""
    if event.get("status") != "booked":
        return None
    start = datetime.fromisoformat(event["start"])
    if start - timedelta(hours=1) <= now < start:
        return HOUR_BEFORE
    evening = start.date() - timedelta(days=1)
    opens = datetime.combine(evening, EVENING_START, _TZ)
    if opens <= now < datetime.combine(evening, EVENING_END, _TZ):
        # Someone who booked this same evening does not need to be told again
        booked_at = event.get("moved_at") or event.get("booked_at")
        if not booked_at or datetime.fromisoformat(booked_at) < opens:
            return DAY_BEFORE
    return None


def reminder_text(event: dict, kind: str) -> str:
    start = datetime.fromisoformat(event["start"])
    at = start.strftime("%I:%M %p").lstrip("0")
    if kind == DAY_BEFORE:
        when = f"naalaiku ({start:%A} {start.day} {start:%B}) {at}-ku"
    else:
        when = f"innaiku {at}-ku"
    return (f"⏰ Reminder: unga booking {when} irukku.\n\n"
            f"Velai: {event['service']}\n"
            f"Address: {event['address']}\n"
            f"Job ID: {event['id']}")


def send_due(send, now: datetime | None = None) -> int:
    """Send every reminder that is due. send(chat_id, text) delivers one message. Returns how many were sent."""
    now = now or datetime.now(_TZ)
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
                send(event["phone"].lstrip("+"), reminder_text(event, kind))
            except Exception as e:
                # 400/403: the customer blocked the bot or is not on Telegram, so trying again cannot help
                if not (isinstance(e, urllib.error.HTTPError) and e.code in (400, 403)):
                    storage.release("calendar", event["id"], kind)
                raise
            sent += 1
            print("Reminder sent:", event["id"], kind)
        except Exception as e:
            print("Reminder failed:", event.get("id"), type(e).__name__)
    return sent


def _keep_awake():
    url = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")  # set by Render itself
    if url:
        with urllib.request.urlopen(url + "/", timeout=30) as resp:
            resp.read()


def run_forever(send, worker_chat_id: str = ""):
    last_visit = time.monotonic()
    while True:
        try:
            send_due(send)
        except Exception as e:  # e.g. database not reachable: try again in a minute
            print("Reminder check failed:", type(e).__name__)
        try:
            worker_day.send_summary(send, worker_chat_id)
        except Exception as e:
            print("Morning summary failed:", type(e).__name__)
        if time.monotonic() - last_visit >= KEEP_AWAKE_SECONDS:
            last_visit = time.monotonic()
            try:
                _keep_awake()
            except Exception as e:
                print("Keep-awake visit failed:", type(e).__name__)
        time.sleep(CHECK_SECONDS)
