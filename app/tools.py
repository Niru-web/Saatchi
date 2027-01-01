"""Tools the agent can call. The customer's phone number is always supplied by the
server from the incoming message, never by the model, so one customer can never act on another's record."""
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from . import address_check, bookings, calendar_tool, config, language, storage

_TZ = ZoneInfo(config.TIMEZONE)

_QUOTE_ITEMS = {
    "type": "array",
    "description": "Work items",
    "items": {
        "type": "object",
        "properties": {
            "service_key": {"type": "string"},
            "quantity": {"type": "integer"},
        },
        "required": ["service_key", "quantity"],
    },
}

# Declarations shown to Gemini (JSON schema)
DECLARATIONS = [
    {
        "name": "get_free_slots",
        "description": "List the worker's free start times on a date. Always call this before offering times.",
        "parameters": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "Date as YYYY-MM-DD"},
                "duration_hours": {"type": "number", "description": "Expected job length in hours, default 1"},
                "job_id": {"type": "string", "description": "Only when moving a booking: its job ID"},
            },
            "required": ["date"],
        },
    },
    {
        "name": "book_job",
        "description": "Book a job only after the customer has agreed to a specific date and time from get_free_slots.",
        "parameters": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "start_time": {"type": "string", "description": "HH:MM, 24-hour, one of the free slots"},
                "duration_hours": {"type": "number"},
                "service": {"type": "string", "description": "Short name of the work, e.g. 'Ceiling fan installation x2'"},
                "address": {"type": "string"},
                "details": {"type": "string", "description": "Anything the worker should know before arriving"},
            },
            "required": ["date", "start_time", "service", "address"],
        },
    },
    {
        "name": "cancel_booking",
        "description": "Cancel one of this customer's bookings, only when they clearly ask to cancel it.",
        "parameters": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "description": "e.g. JOB-4E094E, from the customer memory"},
                "reason": {"type": "string", "description": "Only if the customer said why"},
            },
            "required": ["job_id"],
        },
    },
    {
        "name": "reschedule_booking",
        "description": ("Move one of this customer's bookings to another time. Call it only after the customer picked "
                        "a time from get_free_slots. Never cancel and book again to move a booking."),
        "parameters": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "description": "e.g. JOB-4E094E, from the customer memory"},
                "date": {"type": "string", "description": "New date, YYYY-MM-DD"},
                "start_time": {"type": "string", "description": "New start, HH:MM, 24-hour, one of the free slots"},
                "reason": {"type": "string", "description": "Only if the customer said why"},
            },
            "required": ["job_id", "date", "start_time"],
        },
    },
    {
        "name": "get_quote",
        "description": "Estimate the price from the worker's rate card. Use the rate card keys listed in the system rules.",
        "parameters": {
            "type": "object",
            "properties": {
                "items": _QUOTE_ITEMS,
            },
            "required": ["items"],
        },
    },
    {
        "name": "update_customer_profile",
        "description": "Save facts the customer shares: their name, address, a preference or a useful note.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "address": {"type": "string"},
                "preference": {"type": "string"},
                "note": {"type": "string"},
            },
        },
    },
    {
        "name": "escalate_to_worker",
        "description": ("Send something to the worker for a decision: work that needs a site visit, a price above "
                        "the auto-approve limit, a complaint, an emergency, or anything you are unsure about."),
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["job", "emergency", "other"],
                         "description": ("job: work or a price the worker must say YES or NO to. "
                                         "emergency: sparks, burning smell, shock. other: complaint or question")},
                "reason": {"type": "string", "description": "Why the worker has to decide. Only the worker sees this"},
                "summary": {"type": "string", "description": ("The work in one short line, e.g. 'Full house rewiring, "
                                                              "2 BHK'. The customer sees this too")},
                "items": {**_QUOTE_ITEMS, "description": "The get_quote items, when the price needs approval"},
            },
            "required": ["kind", "reason", "summary"],
        },
    },
]


def _now() -> str:
    return datetime.now(_TZ).isoformat(timespec="seconds")


class ToolRunner:
    """Runs one tool call for one customer."""

    def __init__(self, worker: dict, record: dict, lang: str = language.TANGLISH):
        self.worker = worker
        self.record = record  # customer memory record, updated in place
        self.phone = record["_id"]
        self.lang = lang
        self.booked = []   # job IDs booked in this turn
        self.question = None  # the address question asked in this turn, see address_check.py
        self.replies = []  # exact answers for the customer, used instead of the model's own words

    def run(self, name: str, args: dict) -> dict:
        fn = getattr(self, f"_{name}", None)
        if fn is None:
            return {"error": f"Unknown tool {name}"}
        try:
            return fn(**(args or {}))
        except TypeError as e:
            return {"error": f"Bad arguments for {name}: {e}"}

    def _get_free_slots(self, date, duration_hours=1.0, job_id=""):
        if job_id:
            event = next((e for e in bookings.upcoming(self.phone) if e["id"] == job_id.strip().upper()), None)
            if not event:
                return self._no_such_booking()
            length = datetime.fromisoformat(event["end"]) - datetime.fromisoformat(event["start"])
            free = calendar_tool.free_slots(self.worker, date, length.total_seconds() / 3600, ignore_job=event["id"])
        else:
            free = calendar_tool.free_slots(self.worker, date, float(duration_hours or 1.0))
        if "day" in free and self.lang in (language.TAMIL, language.HINDI):
            # So the model never has to translate a date itself
            free["day_for_customer"] = language.day_text(datetime.strptime(date, "%Y-%m-%d"), self.lang)
        return free

    def _confirmed_address(self, address: str) -> str | None:
        """The address to book, or None when the customer has to be asked first."""
        check = address_check.current(self.record)
        if not check:
            return None if self.record["jobs"] else address  # the first booking: they have just given it
        if check["status"] == address_check.CONFIRMED:
            return check["address"] if address_check.similar(address, check["address"]) else None
        # They answered the question with another address
        same = address_check.equal if check["status"] == address_check.DIFFERENT else address_check.similar
        return None if not address or same(address, check["address"]) else address

    def _ask_address(self, address: str, booking: dict) -> dict:
        saved = self.record.get("address") or ""
        if saved and (not address or address_check.similar(address, saved) and len(address) < len(saved)):
            address = saved  # the model often shortens it
        self.question = address_check.ask(self.record, address, booking)
        self.replies.append(address_check.question(self.question, self.lang))
        return {"booked": False, "reason": "the customer is being asked to confirm the address"}

    def answer_address(self, answer: str) -> str:
        """The customer tapped or typed 'same' or 'different'. Returns the reply."""
        check, texts = self.record["address_check"], address_check.TEXTS[self.lang]
        if answer == address_check.OTHER:
            check["status"] = address_check.DIFFERENT
            return texts["new"]
        check["status"] = address_check.CONFIRMED
        result = self._book_job(**check["booking"], address=check["address"])
        if not result.get("booked"):
            return texts["taken"]
        return bookings.text(bookings.BOOKED, self.lang, self.worker["name"], storage.get("calendar", result["job_id"]))

    def _book_job(self, date, start_time, service, address="", duration_hours=1.0, details=""):
        if self.question:
            return {"booked": False, "reason": "the customer must first confirm the address of the other booking"}
        confirmed = self._confirmed_address(address)
        if confirmed is None:
            # Ask only about a time that can be booked
            free = calendar_tool.free_slots(self.worker, date, float(duration_hours or 1.0))
            if start_time in free.get("slots", []):
                return self._ask_address(address, {"date": date, "start_time": start_time, "service": service,
                                                   "duration_hours": float(duration_hours or 1.0), "details": details})
        else:
            address = confirmed
        result = calendar_tool.book(self.worker, self.phone, date, start_time,
                                    float(duration_hours or 1.0), service, address, details)
        if result.get("booked"):
            self.booked.append(result["job_id"])
            result["day_for_customer"] = language.day_text(datetime.strptime(date, "%Y-%m-%d"), self.lang)
            self.record["jobs"].append({
                "job_id": result["job_id"], "date": date, "time": start_time,
                "service": service, "address": address, "status": "booked",
            })
            self.record.pop("address_check", None)  # the next booking is asked again
            if address:
                self.record["address"] = address  # shown in the next question. Every job keeps its own address
        return result

    def _cancel_booking(self, job_id="", reason=""):
        return self._booking_changed(
            bookings.cancel(self.phone, job_id, self.record.get("name") or "", reason), "Cancel")

    def _reschedule_booking(self, date, start_time, job_id="", reason=""):
        return self._booking_changed(
            bookings.move(self.worker, self.phone, date, start_time, job_id, self.record.get("name") or "", reason),
            f"Move to {date} {start_time}")

    def _no_such_booking(self) -> dict:
        return {"reason": "this customer has no such upcoming booking. Ask which one they mean",
                "upcoming_bookings": [{"job_id": e["id"], "service": e["service"], "time": bookings.when(e["start"])}
                                      for e in bookings.upcoming(self.phone)]}

    def _booking_changed(self, res: dict, wish: str) -> dict:
        """Write the customer's answer from what really happened in the calendar."""
        result, event = res["result"], res["event"]
        if result == bookings.NOT_FOUND:
            return {"changed": False, **self._no_such_booking()}
        if result == bookings.SLOT_NOT_FREE:
            return {"changed": False, "reason": "the new time is not free, the old booking is unchanged. Offer other times",
                    "free_slots": res["free"]}
        if result == bookings.SAME_TIME:
            return {"changed": False, "reason": "the booking is already at this time. Ask for the new time"}
        if result == bookings.TOO_LATE:
            summary = f"{wish}: {event['id']}, {event['service']}, {bookings.when(event['start'])}"
            if not any(t["summary"] == summary for t in self.record["open_tickets"]):
                self._escalate_to_worker("Customer asked less than 2 hours before the slot. It is still booked.",
                                         summary, kind="other")
        self.replies.append(bookings.text(result, self.lang, self.worker["name"], event, res.get("old_start", "")))
        for job in self.record["jobs"]:
            if job["job_id"] == event["id"]:
                bookings.update_job(job, event)
        return {"changed": result in (bookings.CANCELLED, bookings.MOVED), "result": result}

    def _get_quote(self, items):
        card = self.worker["rate_card"]
        lines, total, unknown = [], 0, []
        for item in items:
            key, qty = item.get("service_key"), int(item.get("quantity", 1) or 1)
            if key not in card:
                unknown.append(key)
                continue
            amount = card[key]["price"] * qty
            total += amount
            lines.append({"item": card[key]["label"], "qty": qty, "unit_price": card[key]["price"], "amount": amount})
        return {
            "lines": lines,
            "labour_total": total,
            "currency": "INR",
            "unknown_items": unknown,
            "note": "Labour only. Parts are extra at shop price. Final price confirmed on site.",
            "needs_worker_approval": total > self.worker.get("auto_approve_limit", 2000) or bool(unknown),
        }

    def _update_customer_profile(self, name=None, address=None, preference=None, note=None):
        if name:
            self.record["name"] = name
        if address:
            self.record["address"] = address
        if preference and preference not in self.record["preferences"]:
            self.record["preferences"].append(preference)
        if note:
            self.record["notes"].append({"text": note, "at": _now()})
        return {"saved": True}

    def _escalate_to_worker(self, reason, summary, kind="job", items=None):
        ticket = {"id": uuid.uuid4().hex, "kind": kind if kind in ("job", "emergency", "other") else "job",
                  "reason": reason, "summary": summary, "status": "open", "at": _now()}
        if items:
            quote = self._get_quote(items)
            if quote["needs_worker_approval"] and ticket["kind"] == "other":
                ticket["kind"] = "job"  # a price above the limit always needs the YES / NO buttons
            if quote["lines"] and not quote["unknown_items"]:
                ticket["quote"] = {"lines": quote["lines"], "labour_total": quote["labour_total"]}
        self.record["open_tickets"].append(ticket)
        # telegram_bot.py sends it to the worker right after this turn, see approvals.py
        storage.add("worker_inbox", {**ticket, "customer_phone": self.phone,
                                     "customer_name": self.record.get("name"),
                                     "customer_address": self.record.get("address")})
        return {"sent_to_worker": True, "tell_customer": "The worker will check, and the answer will come in this chat."}
