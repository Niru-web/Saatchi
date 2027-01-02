"""Tools the agent can call. The customer's phone number is always supplied by the
server from the incoming message, never by the model, so one customer can never act on another's record."""
import re
import unicodedata
import uuid
from datetime import datetime

from . import address_check, address_form, bookings, calendar_tool, contact_check, countries, language, same_person, same_service, storage, ticket, workers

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
                "items": {**_QUOTE_ITEMS, "description": "The work and how many, for the length of the job. Always give it for a new booking"},
                "duration_hours": {"type": "number", "description": "Only when somebody said how many hours it takes"},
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
                "start_time": {"type": "string", "description": "One of the free slots, e.g. 9:00 AM"},
                "duration_hours": {"type": "number", "description": "Only when somebody said how many hours it takes"},
                "service": {"type": "string", "description": "Short name of the work, e.g. 'Ceiling fan installation x2'"},
                "address": {"type": "string"},
                "items": {**_QUOTE_ITEMS, "description": ("Every kind of work with the quantity the customer said. Use service_key "
                                                          "\"other\" for work that is not on the rate card")},
                "add_another": {"type": "boolean", "description": ("true only after the customer was asked and said they want "
                                                                   "another booking besides the one they have")},
                "details": {"type": "string", "description": "Anything the worker should know before arriving"},
            },
            "required": ["date", "start_time", "service", "address", "items"],
        },
    },
    {
        "name": "list_bookings",
        "description": ("Show the customer all their upcoming bookings, from the live calendar. Call it whenever they ask which "
                        "bookings they have. The system writes the answer."),
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "cancel_all_bookings",
        "description": ("Cancel every upcoming booking of this customer, only when they clearly ask to cancel all of them. "
                        "The system tells them the result for each one."),
        "parameters": {"type": "object", "properties": {}},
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
                "start_time": {"type": "string", "description": "New start, one of the free slots, e.g. 9:00 AM"},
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
    return datetime.now(workers.tz()).isoformat(timespec="seconds")


class ToolRunner:
    """Runs one tool call for one customer."""

    def __init__(self, worker: dict, record: dict, lang: str = language.TANGLISH):
        self.worker = worker
        self.record = record  # customer memory record, updated in place
        self.phone = record["_id"]
        self.lang = lang
        self.booked = []   # job IDs booked in this turn
        self.handled = set()  # job IDs cancelled, moved or passed to the worker in this turn
        self.finished = False  # the whole answer is in replies, so the model is not asked again
        self.changed = False  # a booking was cancelled or moved in this turn
        self.buttons = ""  # of a question asked in this turn, see address_check.py and same_service.py
        self.price_seen = None  # a total the customer saw on the website before sending the booking
        self.needs_contact = False  # the website must show the form for name and number
        self.asked = []  # (kind, summary) of what the worker was asked in this turn
        self.waiting = ""  # said only when there is no better answer: the worker was already asked for the same change
        self.replies = []  # exact answers for the customer, used instead of the model's own words

    def run(self, name: str, args: dict) -> dict:
        fn = getattr(self, f"_{name}", None)
        if fn is None:
            return {"error": f"Unknown tool {name}"}
        try:
            return fn(**{k: v for k, v in (args or {}).items() if k not in ("change", "booking")})  # those are not for the model
        except TypeError as e:
            return {"error": f"Bad arguments for {name}: {e}"}

    def _get_free_slots(self, date, duration_hours=1.0, job_id="", items=None):
        if job_id:
            event = next((e for e in bookings.upcoming(self.phone) if e["id"] == job_id.strip().upper()), None)
            if not event:
                return self._no_such_booking()
            length = datetime.fromisoformat(event["end"]) - datetime.fromisoformat(event["start"])
            free = calendar_tool.free_slots(self.worker, date, length.total_seconds() / 3600, ignore_job=event["id"])
        else:
            free = calendar_tool.free_slots(self.worker, date, self._job_hours(items, duration_hours))
        if "day" in free and self.lang in (language.TAMIL, language.HINDI):
            # So the model never has to translate a date itself
            free["day_for_customer"] = language.day_text(datetime.strptime(date, "%Y-%m-%d"), self.lang)
        return self._am_pm(free)

    def _job_hours(self, items, said) -> float:
        try:
            return workers.job_hours(self.worker, items, float(said or 1))
        except (KeyError, TypeError, ValueError, AttributeError):  # the model left something out
            return workers.job_hours(self.worker, None, 1)

    @staticmethod
    def _am_pm(free: dict) -> dict:
        """The model offers times exactly as it gets them."""
        return {**free, "slots": [language.clock(s) for s in free["slots"]]} if "slots" in free else free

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
        check = address_check.ask(self.record, address, booking)
        self.buttons = address_check.buttons(check, self.lang)
        self.replies.append(address_check.question(check, self.lang))
        return {"booked": False, "reason": "the customer is being asked to confirm the address"}

    def answer_address(self, answer: str) -> str:
        """The customer tapped or typed 'same' or 'different'. Returns the reply."""
        check, texts = self.record["address_check"], address_check.TEXTS[self.lang]
        if answer == address_check.OTHER:
            check["status"] = address_check.DIFFERENT
            return texts["new"]
        check["status"] = address_check.CONFIRMED
        if not self._book(check["booking"], check["address"]).get("booked"):
            return texts["taken"]
        return "\n\n".join(self.replies)

    def answer_service(self, answer: str) -> str:
        """The customer wants another booking (same_service.ADD), or to move the one with this job ID. Returns the reply."""
        check, texts = self.record["service_check"], same_service.TEXTS[self.lang]
        booking = dict(check["booking"])
        address = booking.pop("address")
        if answer == same_service.ADD:
            check["status"] = same_service.ADD
            self._check_and_book(booking, address)
            return "\n\n".join(self.replies) or texts["taken"]
        result = self._reschedule_booking(booking["date"], booking["start_time"], answer)
        if result.get("result") == bookings.WAITING:
            return self.waiting
        if not self.replies and "upcoming_bookings" in result:  # cancelled or started in the meantime
            return bookings.status_text(self.phone, self.lang)
        return "\n\n".join(self.replies) or texts["taken"]

    def answer_ticket(self, action: str, job_id: str, date: str = "", start_time: str = "") -> str:
        """A button on a website ticket, see ticket.py. Returns the reply."""
        event = next((e for e in bookings.upcoming(self.phone) if e["id"] == job_id), None)
        if action in (ticket.CANCEL, ticket.NO):
            if not event:  # cancelled, started or finished in the meantime
                return bookings.status_text(self.phone, self.lang)
            reply, self.buttons = ticket.question(event, action, self.lang)
            return reply
        if action == ticket.YES:
            self._cancel_booking(job_id)
            return self.waiting or "\n\n".join(self.replies) or bookings.status_text(self.phone, self.lang)
        result = self._reschedule_booking(date, start_time, job_id)
        if result.get("result") == bookings.WAITING:
            return self.waiting
        if event and result.get("result") != bookings.TOO_LATE:
            self.buttons = ticket.buttons(job_id, self.lang)
        if not self.replies and not event:
            return bookings.status_text(self.phone, self.lang)
        return "\n\n".join(self.replies) or same_service.TEXTS[self.lang]["taken"]

    def answer_contact(self) -> str:
        """The customer confirmed the number. Goes on with the booking that waited for it."""
        check = self.record.pop("contact_check")
        self.record["name"] = check["name"] or self.record.get("name")
        self.record["contact"] = {"phone": check["phone"], "verified": check.get("verified", False), "at": _now()}
        if same_person.number(self.record):  # from now on they are the same person as on another channel, also in this turn
            storage.create("customers", self.record)
            storage.change_if("customers", self.phone, {}, {"contact": self.record["contact"]})
            same_person.fill(self.record)
            bookings.sync_jobs(self.record)
        self._tell_contact()
        if "booking" not in check:
            return contact_check.TEXTS[self.lang]["saved"]
        texts = check["booking"].pop("ask_worker", None)
        if texts:
            return self._ask_worker(check["booking"], check["address"], texts)
        return self._book_shown(check["booking"], check["address"])

    def _tell_contact(self) -> None:
        """The worker was asked in the chat before the customer gave a number: who it is, and the number to call."""
        waiting = [t for t in self.record["open_tickets"] if t["status"] == "open" and t.pop("no_contact", None)]
        who = {"customer_name": self.record["name"], "customer_contact": contact_check.worker_line(self.record)}
        for ticket in waiting:
            storage.change_if("worker_inbox", ticket["id"], {}, who)
        if waiting:
            self._escalate_to_worker(workers.say("Customer ippo dhaan number kuduthaanga", "The customer has just given their number"), "; ".join(t["summary"] for t in waiting), kind="other")

    def book_items(self, items: list[dict], date: str, start_time: str, hours: float, address: str, texts: dict) -> str:
        """A booking put together on the website, where the customer saw the price and chose the address. Returns the reply.
        texts: "approval", "no_price" and "waiting", for work that the worker must accept first."""
        quote = self._booking_quote(items)
        booking = {"date": date, "start_time": start_time, "service": ", ".join(f"{i['item']} x{i['qty']}" for i in quote["items"]),
                   "quote": quote, "duration_hours": hours, "details": "", "address_ok": True}
        if quote["labour_total"] is None or quote["labour_total"] > self.worker.get("auto_approve_limit", 2000):
            return self._ask_worker(booking, address, texts)
        self.price_seen = quote["labour_total"]
        return self._book_shown(booking, address)

    def _book_shown(self, booking: dict, address: str) -> str:
        self._check_and_book(booking, address)
        return "\n\n".join(self.replies) or address_check.TEXTS[self.lang]["taken"]

    def _ask_worker(self, booking: dict, address: str, texts: dict) -> str:
        """The worker gets the whole booking with YES and NO. After YES approvals.py books it, so the customer chooses nothing twice."""
        quote = booking["quote"]
        unpriced = quote["labour_total"] is None
        since = (datetime.now(workers.tz()) - contact_check.VALID_FOR * 14).isoformat()
        same = [t for t in self.record["open_tickets"] if (t.get("quote") or {}).get("lines") == quote["items"] and t["at"] > since]
        if any(t["status"] == "approved" and not t.get("used") for t in same) and not any(t["status"] == "open" for t in same):
            self.price_seen = quote["labour_total"]
            return self._book_shown(booking, address)
        wish = {**booking, "address": address}
        waiting = [t for t in same if t["status"] == "open"]
        if any(t.get("booking") == wish for t in waiting):
            return texts["waiting"]
        if booking["start_time"] not in calendar_tool.free_slots(self.worker, booking["date"], booking["duration_hours"]).get("slots", []):
            return address_check.TEXTS[self.lang]["taken"]
        if contact_check.needed(self.record):
            self.finished = self.needs_contact = True
            return contact_check.wait(self.record, {**booking, "ask_worker": texts}, address, self.lang, self.worker["name"])
        for old in waiting:  # another time or address now, or first asked in the chat without one, so a YES to the old request must book nothing
            old["status"] = "replaced"
            storage.change_if("worker_inbox", old["id"], {}, {"replaced": True})
        self._escalate_to_worker("No price is set for this work" if unpriced else "Price is above the limit", booking["service"],
                                 items=[{"service_key": i["service_key"], "quantity": i["qty"]} for i in quote["items"]], booking=wish)
        return texts["no_price" if unpriced else "approval"]

    def _booking_quote(self, items) -> dict | None:
        """{items, labour_total}, or None when the work or the quantity is missing. Never assumes a quantity.
        The total is None when a part of the work is not on the rate card, or has no price there."""
        try:
            counts = [int(i["quantity"]) for i in items or []]
            quote = self._get_quote(items or [])
            others = [{"service_key": "other", "item": "Other work", "qty": n, "amount": None}
                      for i, n in zip(items or [], counts) if i.get("service_key") not in self.worker["rate_card"]]
        except (KeyError, TypeError, ValueError, AttributeError):
            return None
        if not counts or min(counts) < 1:
            return None
        return {"items": quote["lines"] + others, "labour_total": None if others else quote["labour_total"]}

    def _price_was_shown(self, total: int) -> bool:
        """Did the bot write this total to the customer within the last day?"""
        since = (datetime.now(workers.tz()) - address_check.VALID_FOR).isoformat()
        for turn in self.record.get("turns") or []:
            if turn["role"] == "assistant" and turn.get("at", "") > since:
                text = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in turn["text"])
                if re.search(rf"(?<![\d:-]){total}(?![\d:-])", re.sub(r"(?<=\d),(?=\d)", "", text)):
                    return True
        return False

    def _book_job(self, date, start_time, service, address="", items=None, duration_hours=1.0, details="", add_another=False):
        if self.buttons:
            return {"booked": False, "reason": "the customer must first answer the question about the other booking"}
        quote = self._booking_quote(items)
        if quote is None:
            return {"booked": False, "reason": "items with service_key and quantity are missing. If the customer did not say how "
                                               "many, ask them. Never assume a quantity"}
        check = same_service.current(self.record)
        if add_another and check and check["status"] == same_service.ASKED:
            check["status"] = same_service.ADD  # they answered the question in their own words
        return self._check_and_book({"date": date, "start_time": language.clock24(start_time), "service": service, "quote": quote,
                                     "duration_hours": self._job_hours(items, duration_hours), "details": details}, address)

    def _check_and_book(self, booking: dict, address: str) -> dict:
        """Book, or first ask the customer: another one or move the old one, then the address. Both only for a free time."""
        address = address_check.tidy(address)
        free = calendar_tool.free_slots(self.worker, booking["date"], booking["duration_hours"])
        if "error" in free:
            return free
        if booking["start_time"] not in free["slots"]:
            result = {"booked": False, "reason": free.get("reason", "slot not free"),
                      "free_slots": [language.clock(s) for s in free["slots"]]}
            own = [e["id"] for e in bookings.upcoming(self.phone)
                   if e["start"][:16] == f"{booking['date']}T{booking['start_time']}"]
            if own:
                result["reason"] = f"this customer already has {own[0]} at this time"
            return result
        quote = booking["quote"]
        known = [j["address"] for j in self.record["jobs"] if j.get("address")]  # the customer confirms these in another question
        if not booking.get("address_ok") and not any(address_check.similar(address, a) for a in known):
            parts = address_form.missing(address, self.worker)
            if parts and not address_form.current(self.record):
                self.finished = True
                self.replies.append(address_form.ask(self.record, address, booking, parts, self.lang, self.worker["name"]))
                return {"booked": False, "reason": "the customer is being asked for the missing part of the address"}
        if contact_check.needed(self.record):
            self.finished = self.needs_contact = True
            self.replies.append(contact_check.wait(self.record, booking, address, self.lang, self.worker["name"]))
            return {"booked": False, "reason": "the customer is being asked for name and mobile number"}
        events = same_service.find(self.phone, booking["service"], quote["items"], self.worker["rate_card"])
        if events and not same_service.may_add(self.record, events):
            check = same_service.ask(self.record, events, {**booking, "address": address}, self.lang)
            self.buttons = same_service.buttons(check, self.lang)
            self.replies.append(check["text"])
            return {"booked": False, "reason": "the customer is being asked whether to add another booking or move the old one"}
        confirmed = address if booking.get("address_ok") else self._confirmed_address(address)
        if confirmed is None:
            return self._ask_address(address, booking)
        if quote["labour_total"] not in (None, self.price_seen) and not self._price_was_shown(quote["labour_total"]):
            return {"booked": False, "labour_total": quote["labour_total"],
                    "reason": f"the customer has not seen the price yet. Tell them now: {bookings.price_text(quote, language.ENGLISH)}. "
                              "Ask if you should book it, and call book_job only after they agree"}
        return self._book(booking, confirmed)

    def _book(self, booking: dict, address: str) -> dict:
        """Everything was asked and answered. The confirmation is written here, not by the model."""
        b = booking
        result = calendar_tool.book(self.worker, self.phone, b["date"], b["start_time"], b["duration_hours"], b["service"],
                                    address, b["details"], b.get("quote"))
        if result.get("booked"):
            self.booked.append(result["job_id"])
            self.record["jobs"].append({
                "job_id": result["job_id"], "date": b["date"], "time": b["start_time"],
                "service": b["service"], "address": address, "status": "booked",
            })
            for check in ("address_check", "address_missing", "service_check"):  # the next booking is asked again
                self.record.pop(check, None)
            if address:
                self.record["address"] = address  # shown in the next question. Every job keeps its own address
            self.replies.append(bookings.text(bookings.BOOKED, self.lang, self.worker["name"],
                                              storage.get("calendar", result["job_id"])))
        return result

    def _list_bookings(self):
        self.finished = True
        self.replies.append(bookings.list_text(self.phone, self.lang))
        return {"shown_to_customer": True}

    def _cancel_all_bookings(self):
        """Every booking is tried, also when another one is too late or fails."""
        self.finished = True
        events, results = bookings.upcoming(self.phone), []
        for event in events:
            result = "failed"
            try:
                res = bookings.cancel(self.phone, event["id"], self.record.get("name") or "")
                result, event = res["result"], res["event"] or event
                self._after_change(result, event)
            except Exception as e:
                print("Cancelling failed:", event["id"], type(e).__name__)
                if result == bookings.TOO_LATE:
                    result = "failed"  # the worker was not asked
            results.append((result, event))
        self.replies.append(bookings.all_text(results, self.lang, self.worker["name"]) if events
                            else bookings.list_text(self.phone, self.lang))
        return {"results": {e["id"]: r for r, e in results}}

    def _handled_before(self, job_id: str) -> bool:
        """The model repeats itself, or names no booking after it changed one."""
        job_id = (job_id or "").strip().upper()
        return job_id in self.handled or bool(self.handled and not job_id)

    def _cancel_booking(self, job_id="", reason=""):
        if self._handled_before(job_id):
            return {"changed": False, "reason": "already handled, the customer will be told"}
        return self._booking_changed(
            bookings.cancel(self.phone, job_id, self.record.get("name") or "", reason))

    def _reschedule_booking(self, date, start_time, job_id="", reason=""):
        if self._handled_before(job_id):
            return {"changed": False, "reason": "already handled, the customer will be told"}
        start_time = language.clock24(start_time)
        return self._booking_changed(
            bookings.move(self.worker, self.phone, date, start_time, job_id, self.record.get("name") or "", reason),
            f"{date}T{start_time}:00")

    def _no_such_booking(self) -> dict:
        return {"reason": "this customer has no such upcoming booking. Ask which one they mean",
                "upcoming_bookings": [{"job_id": e["id"], "service": e["service"], "time": bookings.when(e["start"])}
                                      for e in bookings.upcoming(self.phone)]}

    def _booking_changed(self, res: dict, new_start: str = "") -> dict:
        """Write the customer's answer from what really happened in the calendar. new_start: '' for a cancellation."""
        result, event = res["result"], res["event"]
        if result == bookings.NOT_FOUND:
            return {"changed": False, **self._no_such_booking()}
        if result == bookings.SLOT_NOT_FREE:
            return {"changed": False, "reason": "the new time is not free, the old booking is unchanged. Offer other times",
                    "free_slots": self._am_pm(res["free"])}
        if result == bookings.SAME_TIME:
            return {"changed": False, "reason": "the booking is already at this time. Ask for the new time"}
        if not self._after_change(result, event, new_start):
            # Not in replies: the model often repeats the old request when the customer writes about something else
            self.waiting = bookings.asked_text(bookings.WAITING, self.lang, self.worker["name"], event)
            return {"changed": False, "result": bookings.WAITING,
                    "reason": "the worker was already asked for exactly this and has not answered yet, so nothing new was sent. "
                              "Now answer what the customer wrote in the new message"}
        self.replies.append(bookings.text(result, self.lang, self.worker["name"], event, res.get("old_start", "")))
        return {"changed": result in (bookings.CANCELLED, bookings.MOVED), "result": result}

    def _after_change(self, result: str, event: dict, new_start: str = "") -> bool:
        """Ask the worker when it was too late, and keep the customer's memory the same as the calendar.
        False when the worker was already asked for the same and has not answered."""
        self.handled.add(event["id"])
        if result == bookings.TOO_LATE:
            change = {"job_id": event["id"], "start": event["start"], "new_start": new_start}
            waiting = [t for t in self.record["open_tickets"] if t["status"] == "open" and (t.get("change") or {}).get("job_id") == event["id"]]
            if any(t["change"] == change for t in waiting):
                return False
            for old in waiting:  # they want something else now, so a YES to the old request must do nothing
                old["status"] = "replaced"
                storage.change_if("worker_inbox", old["id"], {}, {"replaced": True})
            wish = f"Move to {bookings.when(new_start)}" if new_start else "Cancel"
            self._escalate_to_worker("Customer asked less than 2 hours before the slot. It is still booked.",
                                     f"{wish}: {event['id']}, {event['service']}, {bookings.when(event['start'])}", kind="change", change=change)
        self.changed = True
        self.record.pop("service_check", None)
        for job in self.record["jobs"]:
            if job["job_id"] == event["id"]:
                bookings.update_job(job, event)
        return True

    def _get_quote(self, items):
        card = self.worker["rate_card"]
        lines, total, unknown, unpriced = [], 0, [], []
        for item in items:
            key, qty = item.get("service_key"), int(item.get("quantity", 1) or 1)
            if key not in card:
                unknown.append(key)
                continue
            price = card[key]["price"]  # None: the worker has not set one
            if price is None:
                unpriced.append(key)
            amount = None if price is None else price * qty
            total += amount or 0
            lines.append({"service_key": key, "item": card[key]["label"], "qty": qty, "unit_price": price, "amount": amount})
        return {
            "lines": lines,
            "labour_total": None if unpriced else total,
            "currency": countries.currency(workers.country()),
            "unknown_items": unknown,
            "note": "Labour only. Parts are extra at shop price. Final price confirmed on site." if not unpriced else
                    f"No price is set for {', '.join(unpriced)}. Never name a price or a total. Call escalate_to_worker with these items",
            "needs_worker_approval": total > self.worker.get("auto_approve_limit", 2000) or bool(unknown or unpriced),
        }

    def _update_customer_profile(self, name=None, address=None, preference=None, note=None):
        if name:
            self.record["name"] = name
        if address:
            self.record["address"] = address_check.tidy(address)
        if preference and preference not in self.record["preferences"]:
            self.record["preferences"].append(preference)
        if note:
            self.record["notes"].append({"text": note, "at": _now()})
        return {"saved": True}

    def _escalate_to_worker(self, reason, summary, kind="job", items=None, change=None, booking=None):
        """change and booking are not from the model. change: from _after_change(), what YES does: {job_id, start, new_start}.
        booking: from _ask_worker(), what YES books."""
        ticket = {"id": uuid.uuid4().hex, "kind": "change" if change else kind if kind in ("job", "emergency", "other") else "job",
                  "reason": reason, "summary": summary, "status": "open", "at": _now()}
        if change:
            ticket["change"] = change
        if booking:
            ticket["booking"] = booking
        if contact_check.needed(self.record) and not change:
            ticket["no_contact"] = self.needs_contact = True
            contact_check.expect(self.record)
        if items:
            quote = self._get_quote(items)
            if quote["needs_worker_approval"] and ticket["kind"] == "other":
                ticket["kind"] = "job"  # a price above the limit always needs the YES / NO buttons
            if quote["lines"] and not quote["unknown_items"]:
                ticket["quote"] = {"lines": quote["lines"], "labour_total": quote["labour_total"]}
        self.record["open_tickets"].append(ticket)
        storage.add("worker_inbox", {**ticket, "customer_phone": self.phone,
                                     "customer_name": self.record.get("name"),
                                     "customer_address": booking["address"] if booking else self.record.get("address"),
                                     "customer_contact": contact_check.worker_line(self.record)})
        # telegram_bot.py sends it to the worker right after this turn, see approvals.py
        if not change and not booking:
            self.asked.append((ticket["kind"], summary))
        return {"sent_to_worker": True, "tell_customer": "The worker will check, and the answer will come in this chat."}
