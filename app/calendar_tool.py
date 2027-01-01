"""Worker calendar: finds free slots and books jobs.

Bookings are kept by storage.py. Same function signatures will later call the Google Calendar API.
"""
import threading
import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import config, storage

_TZ = ZoneInfo(config.TIMEZONE)
_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
lock = threading.Lock()  # held while a slot is checked and then taken


def _parse_hm(text: str) -> time:
    return datetime.strptime(text, "%H:%M").time()


def day_label(day: date, today: date) -> str:
    """'Friday 01 January 2027 (tomorrow)', so the model never has to work out relative days itself."""
    text = day.strftime("%A %d %B %Y")
    near = {0: "today", 1: "tomorrow", 2: "day after tomorrow"}.get((day - today).days)
    return f"{text} ({near})" if near else text


def free_slots(worker: dict, date_str: str, duration_hours: float = 1.0, ignore_job: str = "") -> dict:
    """Return free start times on a date, in 1-hour steps inside working hours.
    ignore_job: a booking that is being moved, so its own time counts as free."""
    try:
        day = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return {"error": "Date must be YYYY-MM-DD"}
    now = datetime.now(_TZ)
    label = day_label(day, now.date())
    if day < now.date():
        return {"date": date_str, "day": label, "slots": [], "reason": "date is in the past"}
    wh = worker["working_hours"]
    if _DAYS[day.weekday()] not in wh["days"]:
        return {"date": date_str, "day": label, "slots": [], "reason": f"{_DAYS[day.weekday()]} is a holiday"}

    if (storage.get("worker_days", day.isoformat()) or {}).get("leave"):
        return {"date": date_str, "day": label, "slots": [], "reason": f"{worker['name']} is on leave this day"}

    start = datetime.combine(day, _parse_hm(wh["start"]), _TZ)
    end = datetime.combine(day, _parse_hm(wh["end"]), _TZ)
    length = timedelta(hours=duration_hours)
    busy = [(datetime.fromisoformat(e["start"]), datetime.fromisoformat(e["end"]))
            for e in storage.all_docs("calendar") if e["date"] == date_str and e["status"] != "cancelled" and e["id"] != ignore_job]

    slots, t, too_late = [], start, True
    while t + length <= end:
        clashes = any(t < b_end and t + length > b_start for b_start, b_end in busy)
        if t > now + timedelta(hours=1):
            too_late = False
            if not clashes:
                slots.append(t.strftime("%H:%M"))
        t += timedelta(hours=1)
    result = {"date": date_str, "day": label, "slots": slots}
    if not slots:
        # Without a reason the model tells the customer the day is booked, even when it is just late in the day
        if day == now.date() and too_late:
            result["reason"] = "too late to book for today, working time is over (this does not mean it is booked)"
        else:
            result["reason"] = f"no free gap of {duration_hours:g} hour(s) left on this day"
    return result


def book(worker: dict, phone: str, date_str: str, start_hm: str, duration_hours: float,
         service: str, address: str, details: str, quote: dict | None = None) -> dict:
    """Book a slot after checking it is still free. quote: {items, labour_total or None}, kept with the booking."""
    with lock:
        available = free_slots(worker, date_str, duration_hours)
        if "error" in available:
            return available
        if start_hm not in available["slots"]:
            return {"booked": False, "reason": available.get("reason", "slot not free"), "free_slots": available["slots"]}
        start = datetime.combine(datetime.strptime(date_str, "%Y-%m-%d").date(), _parse_hm(start_hm), _TZ)
        event = {
            "id": "JOB-" + uuid.uuid4().hex[:6].upper(),
            "date": date_str,
            "start": start.isoformat(),
            "end": (start + timedelta(hours=duration_hours)).isoformat(),
            "phone": phone,
            "service": service,
            "address": address,
            "details": details,
            "status": "booked",
            "booked_at": datetime.now(_TZ).isoformat(timespec="seconds"),
            **(quote or {}),
        }
        storage.add("calendar", event)
    return {"booked": True, "job_id": event["id"], "date": date_str, "time": start_hm, "service": service}
