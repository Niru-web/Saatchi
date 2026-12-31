"""Worker calendar: finds free slots and books jobs.

Bookings are kept by storage.py. Same function signatures will later call the Google Calendar API.
"""
import threading
import uuid
from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo

from . import config, storage

_TZ = ZoneInfo(config.TIMEZONE)
_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_lock = threading.Lock()


def _parse_hm(text: str) -> time:
    return datetime.strptime(text, "%H:%M").time()


def free_slots(worker: dict, date_str: str, duration_hours: float = 1.0) -> dict:
    """Return free start times on a date, in 1-hour steps inside working hours."""
    try:
        day = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return {"error": "Date must be YYYY-MM-DD"}
    now = datetime.now(_TZ)
    if day < now.date():
        return {"date": date_str, "slots": [], "reason": "date is in the past"}
    wh = worker["working_hours"]
    if _DAYS[day.weekday()] not in wh["days"]:
        return {"date": date_str, "slots": [], "reason": f"{_DAYS[day.weekday()]} is a holiday"}

    start = datetime.combine(day, _parse_hm(wh["start"]), _TZ)
    end = datetime.combine(day, _parse_hm(wh["end"]), _TZ)
    length = timedelta(hours=duration_hours)
    busy = [(datetime.fromisoformat(e["start"]), datetime.fromisoformat(e["end"]))
            for e in storage.all_docs("calendar") if e["date"] == date_str and e["status"] != "cancelled"]

    slots, t = [], start
    while t + length <= end:
        clashes = any(t < b_end and t + length > b_start for b_start, b_end in busy)
        if not clashes and t > now + timedelta(hours=1):
            slots.append(t.strftime("%H:%M"))
        t += timedelta(hours=1)
    return {"date": date_str, "slots": slots}


def book(worker: dict, phone: str, date_str: str, start_hm: str, duration_hours: float,
         service: str, address: str, details: str) -> dict:
    """Book a slot after checking it is still free."""
    with _lock:
        available = free_slots(worker, date_str, duration_hours)
        if "error" in available:
            return available
        if start_hm not in available["slots"]:
            return {"booked": False, "reason": "slot not free", "free_slots": available["slots"]}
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
        }
        storage.add("calendar", event)
    return {"booked": True, "job_id": event["id"], "date": date_str, "time": start_hm, "service": service}
