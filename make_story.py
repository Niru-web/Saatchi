"""Makes app/pages/story.json: one sample job for the home page, run through the product's own code.

No message on the home page is written by hand. After changing a message in the product, run

    python make_story.py

test_offline.py fails while the page and the product differ. The customer, the job ID and the dates are samples.
No AI, no network and no real data: everything happens in a temporary folder.
"""
import contextlib
import io
import json
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

import telegram_bot
from app import approvals, bookings, calendar_tool, config, language, post_job, reminders, storage, worker_day, workers

FILE = Path(__file__).parent / "app" / "pages" / "story.json"
JOB, OTHER, NAME, ADDRESS, QUANTITY = "JOB-SAMPLE", "JOB-SAMPLE2", "Sample Customer", "Velachery", 6
CUSTOMER, WORKER_CHAT = "1", "777"  # Telegram chats that do not exist


class _Morning(datetime):
    """7 AM on the day of the job, so the texts never depend on the day this runs."""
    @classmethod
    def now(cls, tz=None):
        return cls(2027, 1, 12, 7, 0, tzinfo=tz)


def _one_job(lang: str, worker: dict, pdf_to: Path | None) -> dict:
    sent = []

    def call(method, **p):
        rows = json.loads(p["reply_markup"])["inline_keyboard"] if p.get("reply_markup") else []
        sent.append({"to": str(p["chat_id"]), "text": p["text"], "buttons": [b["text"] for row in rows for b in row]})
        return {"ok": True}

    def last(chat: str) -> dict:
        return next(m for m in reversed(sent) if m["to"] == chat)

    def worker_sends(text: str) -> None:
        assert telegram_bot.handle_command(WORKER_CHAT, WORKER_CHAT, text, worker["name"], _Morning.now(ZoneInfo(config.TIMEZONE)))

    fan = worker["rate_card"]["fan_install"]
    label, total = fan["label"], fan["price"] * QUANTITY
    event = {"id": JOB, "phone": f"+{CUSTOMER}", "service": label, "address": ADDRESS, "details": "", "status": "booked",
             "date": "2027-01-12", "start": "2027-01-12T09:00:00+05:30", "end": "2027-01-12T15:00:00+05:30",
             "items": [{"item": label, "qty": QUANTITY}], "labour_total": total}
    storage.add("customers", {"_id": f"+{CUSTOMER}", "name": NAME, "language": lang,
                              "jobs": [{"job_id": JOB, "service": label, "address": ADDRESS}]})
    out = {"price": fan["price"], "quantity": QUANTITY, "total": total, "label": label, "job": JOB}
    with mock.patch.object(telegram_bot, "call", call):
        ticket = {"id": "1", "kind": "job", "customer_name": NAME, "customer_address": ADDRESS, "summary": f"{label} x{QUANTITY}",
                  "reason": f"Labour quote above Rs. {worker['auto_approve_limit']}",
                  "quote": {"lines": [{"item": label, "qty": QUANTITY, "amount": total}], "labour_total": total}}
        storage.add("worker_inbox", ticket)
        approvals.send_pending(call, WORKER_CHAT)
        out["ask"], out["ask_buttons"] = last(WORKER_CHAT)["text"], last(WORKER_CHAT)["buttons"]
        out["approved"] = approvals.customer_text(ticket, approvals.YES, worker["name"], lang)

        storage.add("calendar", event)
        out["booked"] = bookings.text(bookings.BOOKED, lang, worker["name"], event)
        telegram_bot.notify_worker(f"{label} x{QUANTITY}", [JOB])
        out["alert"] = last(WORKER_CHAT)["text"]
        out["evening"] = reminders.reminder_text(event, reminders.DAY_BEFORE, lang)
        out["hour"] = reminders.reminder_text(event, reminders.HOUR_BEFORE, lang)
        out["summary"] = worker_day.summary_text(date(2027, 1, 12))

        out["done_sent"] = f"/done {JOB} {total} fans fitted"
        worker_sends(out["done_sent"])
        out["done"] = last(CUSTOMER)["text"]
        _, out["verified"], pdf = post_job.handle_customer_post_job_reply(CUSTOMER, "CONFIRM")
        if pdf_to and lang == language.ENGLISH:
            pdf_to.write_bytes(pdf.read_bytes())
        out["told"] = telegram_bot.customer_paid(CUSTOMER, JOB, worker["name"])
        out["check"] = last(WORKER_CHAT)["text"]
        worker_sends(f"PAID {JOB}")
        out["rate"], out["paid"] = last(CUSTOMER)["text"], last(WORKER_CHAT)["text"]

        out["leave_said"] = "naalaiku leave"
        worker_sends(out["leave_said"])
        out["leave"] = last(WORKER_CHAT)["text"]
        # A second booking, which the customer first moves and then cancels
        storage.add("calendar", {**event, "id": OTHER, "date": "2027-01-14", "start": "2027-01-14T09:00:00+05:30", "end": "2027-01-14T15:00:00+05:30"})
        assert bookings.move(worker, f"+{CUSTOMER}", "2027-01-15", "10:00", OTHER, NAME)["result"] == bookings.MOVED
        approvals.send_notices(call, WORKER_CHAT)
        out["moved"] = last(WORKER_CHAT)["text"]
        assert bookings.cancel(f"+{CUSTOMER}", OTHER, NAME)["result"] == bookings.CANCELLED
        approvals.send_notices(call, WORKER_CHAT)
        out["cancelled"] = last(WORKER_CHAT)["text"]
    return out


def make(pdf_to: Path | None = None) -> dict:
    """{language: the messages of the job}"""
    worker = json.loads((Path(__file__).parent / "data" / "worker.json").read_text(encoding="utf-8"))
    story = {}
    for lang in language.ALL:
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            data = Path(folder)
            (data / "worker.json").write_text(json.dumps(worker), encoding="utf-8")
            with contextlib.ExitStack() as patches:
                for target, values in ((config, {"DATA_DIR": data, "MONGODB_URI": "", "UPI_ID": "sample@example"}),  # no real UPI ID
                                       (post_job, {"INVOICES_DIR": data, "_now": lambda: "2027-01-12 15:10"}),
                                       (telegram_bot, {"WORKER_CHAT_ID": WORKER_CHAT, "TOKEN": "x"}),
                                       *((module, {"datetime": _Morning}) for module in (worker_day, bookings, calendar_tool))):
                    patches.enter_context(mock.patch.multiple(target, **values))
                patches.enter_context(workers.acting_for(workers.RAVI))
                story[lang] = _one_job(lang, worker, pdf_to)
    return story


if __name__ == "__main__":
    FILE.write_text(json.dumps(make(Path(sys.argv[1]) if len(sys.argv) > 1 else None), ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8", newline="\n")
    print("Written:", FILE)
