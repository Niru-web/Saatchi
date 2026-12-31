"""Tools the agent can call. The customer's phone number is always supplied by the
server from the incoming message, never by the model, so one customer can never act on another's record."""
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from . import calendar_tool, config, storage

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

    def __init__(self, worker: dict, record: dict):
        self.worker = worker
        self.record = record  # customer memory record, updated in place
        self.phone = record["_id"]

    def run(self, name: str, args: dict) -> dict:
        fn = getattr(self, f"_{name}", None)
        if fn is None:
            return {"error": f"Unknown tool {name}"}
        try:
            return fn(**(args or {}))
        except TypeError as e:
            return {"error": f"Bad arguments for {name}: {e}"}

    def _get_free_slots(self, date, duration_hours=1.0):
        return calendar_tool.free_slots(self.worker, date, float(duration_hours or 1.0))

    def _book_job(self, date, start_time, service, address, duration_hours=1.0, details=""):
        result = calendar_tool.book(self.worker, self.phone, date, start_time,
                                    float(duration_hours or 1.0), service, address, details)
        if result.get("booked"):
            self.record["jobs"].append({
                "job_id": result["job_id"], "date": date, "time": start_time,
                "service": service, "address": address, "status": "booked",
            })
            if address and not self.record.get("address"):
                self.record["address"] = address
        return result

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
