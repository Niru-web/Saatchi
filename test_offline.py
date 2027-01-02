"""Checks that work without an API key: phone numbers, knowledge search, calendar, quotes and storage.

Everything runs on a temporary copy of data/, never on the real files or the real database.
To also check MongoDB, start a local one and set TEST_MONGODB_URI=mongodb://localhost:27017
(it uses and deletes a database called saatchi_test).
"""
import json
import re
import os
import shutil
import tempfile
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from unittest import mock
import contextlib
import html
import threading

from app import address_check, agent as agent_module, approvals, booking_requests, bookings, calendar_tool, channels, config, contact_check, home, join_page, limits, site as site_pages, web, web_chat, worker_page, context, find_page, knowledge, language, language_menu, post_job, ratings, reminders, routing, same_service, signup, storage, translate, whatsapp, worker_day, worker_only, worker_reply, workers
from pymongo.errors import PyMongoError
from app.knowledge import KnowledgeStore
from app.memory import CustomerMemory
from app.phone import normalize_phone
from app.tools import ToolRunner
from app import address_form, countries, letters, alerts, backup, caretaker, cleanup, consent, payments, same_person, ticket, web_code, work_entry, worker_jobs
import restore_backup
import make_story
import telegram_bot

config.MONGODB_URI = config.UPI_ID = config.ADMIN_CHAT_ID = ""  # ignore the real database and UPI ID from .env
telegram_bot.TOKEN = telegram_bot.WORKER_CHAT_ID = ""  # and the real bot
contact_check.ASKED = (channels.WEB,)  # test_number_on_telegram uses both
_consent_needed, consent.needed = consent.needed, lambda customer_id: False  # the tests about consent use the real one
storage.outside = workers.RAVI  # most tests are about him. test_workers_* run without this, like the real server
_real_data = config.DATA_DIR
config.DATA_DIR = Path(tempfile.mkdtemp()) / "data"
post_job.INVOICES_DIR = config.DATA_DIR / "invoices"


def _reset_data():
    """Fresh temporary data: the real worker and knowledge files, one finished job without a rating."""
    shutil.rmtree(config.DATA_DIR, ignore_errors=True)
    shutil.copytree(_real_data / "knowledge", config.DATA_DIR / "knowledge")
    shutil.copy(_real_data / "worker.json", config.DATA_DIR)
    old_job = {"job_id": "JOB-OLD001", "customer_chat_id": "1", "verified_at": "2026-12-29 20:25", "rating": None}
    (config.DATA_DIR / "work_records.json").write_text(json.dumps([old_job]), encoding="utf-8")
    workers.forget_place()
    limits.model = limits.ModelBudget()  # requests of an earlier test do not count


_reset_data()


def test_phone():
    assert normalize_phone("whatsapp:+91 98765 43210") == "+919876543210"
    assert normalize_phone("9876543210") == "+919876543210"
    assert normalize_phone("09876543210") == "+919876543210"
    assert normalize_phone("+1 (415) 555-0100") == "+14155550100"


def test_knowledge():
    ks = KnowledgeStore()
    top = ks.search("fan install price")[0]
    assert "Fans" in top["text"], top
    assert "Warranty" in ks.search("warranty days")[0]["text"]


def test_calendar_and_quote():
    _reset_data()
    worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
    d = date.today() + timedelta(days=1)
    while d.strftime("%a") not in worker["working_hours"]["days"]:
        d += timedelta(days=1)
    ds = d.isoformat()
    slots = calendar_tool.free_slots(worker, ds)["slots"]
    assert slots and slots[0] == "09:00", slots
    record = {"_id": "+919000000009", "jobs": [], "address": None, "preferences": [], "notes": [], "open_tickets": [],
              "turns": [PRICE_SHOWN]}
    runner = ToolRunner(worker, record)
    res = runner.run("book_job", {"date": ds, "start_time": "10:00", "service": "Fan install", "address": "12 Main Road, Velachery",
                                  "items": ONE_FAN})
    assert res["booked"], res
    assert "10:00" not in calendar_tool.free_slots(worker, ds)["slots"]
    again = runner.run("book_job", {"date": ds, "start_time": "10:00", "service": "x", "address": "y", "items": ONE_FAN})
    assert again["booked"] is False and "already has" in again["reason"]
    q = runner.run("get_quote", {"items": [{"service_key": "fan_install", "quantity": 2}]})
    assert q["labour_total"] == 700 and not q["needs_worker_approval"]
    q2 = runner.run("get_quote", {"items": [{"service_key": "rewiring", "quantity": 1}]})
    assert q2["needs_worker_approval"]


def test_relative_dates():
    """31 Dec 2026, 20:19: "naalaiku" is 1 Jan, and today is over, not booked."""
    _reset_data()
    worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))

    class FixedNow(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 31, 20, 19, tzinfo=tz)

    with mock.patch.object(calendar_tool, "datetime", FixedNow), mock.patch.object(context, "datetime", FixedNow):
        today = calendar_tool.free_slots(worker, "2026-12-31")
        assert today["slots"] == [] and "too late" in today["reason"], today
        tomorrow = calendar_tool.free_slots(worker, "2027-01-01")
        assert "11:00" in tomorrow["slots"] and tomorrow["day"] == "Friday 01 January 2027 (tomorrow)", tomorrow
        assert "reason" not in tomorrow
        calendar_tool.book(worker, "+919000000009", "2027-01-01", "09:00", 9, "Wiring", "Adyar", "")
        assert "no free gap" in calendar_tool.free_slots(worker, "2027-01-01")["reason"]

        record = {**CustomerMemory().load("+919000000009"), "turns": [
            {"role": "user", "text": "Naalaiku varamudiyuma?", "at": "2026-12-29T19:26:35+05:30"},
            {"role": "assistant", "text": "Naalaiku (Dec 30) free-a iruku", "at": "2026-12-29T19:26:35+05:30"}]}
        system, recent = context.ContextAssembler(worker, KnowledgeStore()).build(record, "Naalaiku kaalai 11 manikku")
    assert "naalaiku / naalai: Friday 01 January 2027 (tomorrow) = 2027-01-01" in system
    assert recent[0]["text"] == "[Sent Tuesday 29 December 2026, 07:26 PM]\nNaalaiku varamudiyuma?"
    assert recent[1]["text"] == "Naalaiku (Dec 30) free-a iruku"
    assert record["turns"][0]["text"] == "Naalaiku varamudiyuma?"  # the saved turn is not changed


def _check_approval(worker, memory):
    """Meena's 15 fan request: sent once, only the worker can answer, once, and Meena and the agent hear the answer."""
    calls, fail = [], {}

    def call(method, **params):
        if (method, params.get("chat_id")) in fail:
            raise fail[method, params.get("chat_id")]
        calls.append((method, params))

    def tap(data, chat_id=777, user_id=None):
        calls.clear()
        approvals.handle_tap(call, {"id": "q", "data": data, "from": {"id": user_id or chat_id}, "message": {"message_id": 5, "chat": {"id": chat_id}}},
                             "777", worker["name"])
        return [m for m, _ in calls]

    def block():
        return context._memory_block(memory.load("+919000000009"))

    storage.add("worker_inbox", {"id": "old", "reason": "r", "summary": "s", "status": "open"})  # before this feature
    assert approvals.send_pending(call, "") == 0
    fail["sendMessage", "777"] = TimeoutError()
    assert approvals.send_pending(call, "777") == 0
    fail.clear()
    assert approvals.send_pending(call, "777") == 1 and approvals.send_pending(call, "777") == 0
    request = calls[0][1]
    assert "Meena" in request["text"] and "₹5250" in request["text"], request
    yes, no = [b["callback_data"] for b in json.loads(request["reply_markup"])["inline_keyboard"][0]]
    assert len(yes) <= 64 and "Waiting for the worker's answer: 15 fans" in block()

    assert tap(yes, chat_id=919000000009) == ["answerCallbackQuery"] and "Waiting" in block()
    assert tap(yes, user_id=888) == ["answerCallbackQuery"] and "Waiting" in block()  # another account in the worker's chat
    fail["sendMessage", "919000000009"] = TimeoutError()
    assert tap(yes) == ["answerCallbackQuery"]  # not delivered: the buttons stay
    fail.clear()
    assert tap(yes) == ["sendMessage", "answerCallbackQuery", "editMessageText"]
    assert calls[0][1]["chat_id"] == "919000000009" and "₹5250" in calls[0][1]["text"]
    assert tap(no) == ["answerCallbackQuery"]  # already answered
    assert "said YES" in block() and "Rs 5250" in block() and "Waiting" not in block()
    assert "OK sollitaaru" in memory.load("+919000000009")["turns"][-1]["text"]

    # NO to an emergency, from a customer who blocked the bot: the worker is told
    record = memory.load("+919000000009")
    ToolRunner(worker, record).run("escalate_to_worker", {"kind": "emergency", "reason": "Sparks", "summary": "Sparks"})
    memory.save(record)
    calls.clear()
    assert approvals.send_pending(call, "777") == 1
    no = json.loads(calls[0][1]["reply_markup"])["inline_keyboard"][0][1]["callback_data"]
    fail["sendMessage", "919000000009"] = urllib.error.HTTPError("", 403, "", None, None)
    assert tap(no) == ["answerCallbackQuery", "editMessageText"]
    assert "poga mudiyala" in calls[1][1]["text"] and "said NO" in block()


def test_language():
    for text, expected in (("நாளைக்கு வர முடியுமா?", "tamil"), ("Naalaiku varamudiyuma?", "tanglish"),
                           ("Can you come tomorrow morning?", "english"), ("15 fans install panna evlo aagum", "tanglish"),
                           ("More than two fans need repair", "english"), ("Show my bookings", "english"),
                           ("ok", None), ("11 AM", None), ("my fan", None)):
        assert language.detect(text) == expected, text

    def said(*texts):
        return {"turns": [{"role": "user", "text": t} for t in texts] + [{"role": "assistant", "text": "Seri, sollunga"}]}
    assert language.of_customer(said("Naalaiku venum", "I need full house rewiring", "ok")) == "english"
    assert language.of_customer(None) == "tanglish"

    ticket = {"summary": "Rewiring {2 BHK}", "quote": {"labour_total": 5250}}
    for lang, word in (("tamil", "வேலை: Rewiring"), ("english", "Work: Rewiring"), ("tanglish", "Velai: Rewiring")):
        for kind in ("job", "emergency"):
            for answer in (approvals.YES, approvals.NO):
                text = approvals.customer_text({**ticket, "kind": kind}, answer, "Ravi", lang)
                assert "Ravi" in text and (kind == "emergency" or word in text), text
        assert "₹5250" in approvals.customer_text({**ticket, "kind": "job"}, approvals.YES, "Ravi", lang)


def test_large_quote_always_gets_buttons():
    _reset_data()
    worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
    runner = ToolRunner(worker, CustomerMemory().load("+919000000009"))
    for quantity, kind in ((15, "job"), (1, "other")):
        runner.run("escalate_to_worker", {"kind": "other", "reason": "r", "summary": "Fans",
                                          "items": [{"service_key": "fan_install", "quantity": quantity}]})
        assert storage.all_docs("worker_inbox")[-1]["kind"] == kind


def test_worker_only_commands():
    """Customer 555 is refused; worker 777 is not."""
    _reset_data()
    sent, fail = [], set()

    def call(method, **params):
        if params["chat_id"] in fail:
            raise TimeoutError()
        sent.append((params["chat_id"], params["text"]))

    def say(text, user="555", chat=None):
        sent.clear()
        return telegram_bot.handle_command(chat or user, user, text, "Ravi")

    def record(job_id):
        return storage.get("work_records", job_id)

    def job(job_id, status="verified", customer="555"):
        storage.add("work_records", {"job_id": job_id, "customer_chat_id": customer, "customer_name": "Meena",
                                     "service": "Fan", "amount": 700, "status": status, "paid": False,
                                     "verified_at": "2026-12-31 10:00", "rating": None, "review": None})

    storage.add("customers", {**CustomerMemory().load("+555"),
                              "turns": [{"role": "user", "text": "Can you fix my fan today?"}]})
    with mock.patch.object(telegram_bot, "call", call), mock.patch.object(telegram_bot, "WORKER_CHAT_ID", "777"):
        job("JOB-OLD001", status="closed")  # the sample record has no name or amount
        # Refused, and nothing is saved or shown
        job("JOB-OTHER", customer="556")
        before = storage.all_docs("work_records")
        for text in ("/done JOB-X 700 fan", "/DONE", "/done@SaatchiBot JOB-X 1", " /summary", "/summary@SaatchiBot",
                     "/paid", "/paid JOB-OTHER", "PAID JOB-OTHER", "paid job-other"):
            assert say(text), text
            assert sent == [("555", "Sorry, only Ravi can use this command.")], (text, sent)
        assert say("/summary", user="555", chat="777") and "Ravi mattum" in sent[0][1]  # another account in his chat
        assert say("/summary", user="777", chat="-100") and "Ravi mattum" in sent[0][1]
        assert storage.all_docs("work_records") == before

        # Not commands: these go on to the normal conversation
        for text in ("paid", "I paid you yesterday", "hello", "/start", "CONFIRM", "5 Super work"):
            assert not say(text) and not sent, text

        # The customer's PAID only asks the worker, once
        job("JOB-A")
        fail.add("777")
        try:
            say("PAID")
            raise AssertionError("the customer must not be told that the worker knows")
        except TimeoutError:
            assert not sent
        fail.clear()
        assert say("PAID") and [c for c, _ in sent] == ["777", "555"], sent
        assert "PAID JOB-A" in sent[0][1] and "check and confirm" in sent[1][1]
        assert say("payment done") and [c for c, _ in sent] == ["555"]
        assert record("JOB-A")["paid"] is False and record("JOB-A")["status"] == "verified"

        # The worker's PAID
        assert say("PAID", user="777") and "Endha job" in sent[0][1] and "JOB-A" in sent[0][1]  # two are unpaid
        assert say("PAID JOB-NONE", user="777") and "illa" in sent[0][1]
        job("JOB-B", status="awaiting_confirmation")  # a newer job must not hide the rating for JOB-A
        assert say("paid job-a", user="777") and [c for c, _ in sent] == ["555", "777"], sent
        assert record("JOB-A")["paid"] is True and "rating" in sent[0][1]
        assert say("PAID JOB-A", user="777") and [c for c, _ in sent] == ["777"]  # a second time does nothing
        assert post_job.handle_customer_post_job_reply("555", "5 Super")[0] and record("JOB-A")["rating"] == 5
        assert record("JOB-B")["status"] == "awaiting_confirmation"
        assert say("PAID", user="777") and record("JOB-OTHER")["paid"] is True  # the only one left

        # The worker's other commands still work
        assert say("/summary", user="777") and "Paid & Closed Jobs: 2" in sent[0][1]
        storage.add("customers", {**CustomerMemory().load("+555"), "jobs": [{"job_id": "JOB-C", "service": "Fan"}]})
        assert say("/done JOB-C 350 ok", user="777") and [c for c, _ in sent] == ["555", "777"]
        assert record("JOB-C")["amount"] == 350

    # Without WORKER_CHAT_ID nobody is the worker
    with mock.patch.object(telegram_bot, "call", call):
        for user in ("555", "777", ""):
            assert say("/summary", user=user, chat="555") and "Pending" not in sent[0][1]


def test_accidental_rating():
    """A question that starts with a number must never become a public star rating."""
    for text, expected in (
            ("5", (5, "")), (" 4. ", (4, "")), ("5 Super work", (5, "Super work")), ("4 Nice work", (4, "Nice work")),
            ("5/5", (5, "")), ("4 stars", (4, "")), ("5-star", (5, "")), ("5⭐", (5, "")), ("3 star Ravi", (3, "Ravi")),
            ("1 worst, romba late", (1, "worst, romba late")), ("5, romba nalla velai", (5, "romba nalla velai")),
            ("5 super fan fitting", (5, "super fan fitting")), ("5 நல்ல வேலை", (5, "நல்ல வேலை"))):
        assert ratings.parse(text) == expected, (text, ratings.parse(text))
    for text in ("2 fan install panna evlo aagum?", "2 fan install panna evlo aagum", "2 fans", "3 switch replace pannanum",
                 "2 ceiling fans need repair", "3 manikku vaanga", "5 PM", "4 PM ok", "2 BHK full rewiring", "2-3 fans",
                 "3 Gandhi Street, Adyar", "2 nalla fan venum", "1 good electrician please", "5 star fan evlo?", "2 மணிக்கு வாங்க",
                 "2 ஃபேன் மாட்டணும்", "2 ஃபேன் ரிப்பேர் எவ்வளவு ஆகும்", "10", "55", "6", "0", "5th floor", "15 fans", "hello", ""):
        assert ratings.parse(text) is None, (text, ratings.parse(text))
    assert ratings.parse("2", answering_question=True) is None
    assert ratings.parse("2 stars", answering_question=True) == (2, "")
    assert ratings.parse("5 Super", answering_question=True) == (5, "Super")

    # Through the real reply handler
    _reset_data()

    def paid_job(job_id):
        storage.add("work_records", {"job_id": job_id, "customer_chat_id": "555", "customer_name": "Meena", "amount": 700,
                                     "service": "Fan", "status": "verified", "paid": False, "rating": None,
                                     "verified_at": "2026-12-31 10:00", "review": None})
        assert post_job.mark_paid(job_id)

    def chat(text, at):
        record = CustomerMemory().load("+555")
        record["turns"].append({"role": "assistant", "text": text, "at": at})
        storage.add("customers", record)

    def reply(text):
        return post_job.handle_customer_post_job_reply("555", text)[0]

    chat("Ethana fan?", "2026-01-01T10:00:00+05:30")  # asked long before the rating request
    paid_job("JOB-A")
    assert not reply("2 fan install panna evlo aagum?")
    record = storage.get("work_records", "JOB-A")
    assert record["rating"] is None and record["status"] == "awaiting_rating"  # can still be rated
    assert post_job.get_profile_stats()["review_count"] == 0
    assert reply("5") and storage.get("work_records", "JOB-A")["rating"] == 5

    paid_job("JOB-B")
    chat("Ethana fan install pannanum?", "2099-01-01T10:00:00+05:30")
    assert not reply("2") and storage.get("work_records", "JOB-B")["rating"] is None
    chat("Nandri!", "2099-01-01T10:01:00+05:30")
    assert reply("4") and storage.get("work_records", "JOB-B")["rating"] == 4


PHONE = "+919000000009"
ONE_FAN = [{"service_key": "fan_install", "quantity": 1}]
# A booking is made only after the customer saw the price
PRICE_SHOWN = {"role": "assistant", "text": "Labour Rs. 350 or Rs. 150", "at": "2099-01-01T10:00:00+05:30"}


def _future_day(worker, days=7):
    d = datetime.now(workers.tz()).date() + timedelta(days=days)
    while d.strftime("%a") not in worker["working_hours"]["days"]:
        d += timedelta(days=1)
    return d


def _check_bookings(worker):
    """Cancel and move, on whichever storage is in use."""
    tz = workers.tz()
    d1 = _future_day(worker)
    d2 = _future_day(worker, (d1 - datetime.now(tz).date()).days + 1)
    day, next_day = d1.isoformat(), d2.isoformat()

    def book(at, hours=1):
        res = calendar_tool.book(worker, PHONE, day, at, hours, "Fan", "Adyar", "")
        assert res["booked"], res
        return res["job_id"]

    def free(on):
        return calendar_tool.free_slots(worker, on)["slots"]

    # change_if: all or nothing
    a = book("13:00")
    assert not storage.change_if("calendar", a, {"status": "booked", "phone": "+1"}, {"status": "x"}, ["date"])
    assert not storage.change_if("calendar", "JOB-NONE", {}, {"status": "x"}) and not storage.get("calendar", "JOB-NONE")
    assert storage.get("calendar", a)["status"] == "booked" and storage.get("calendar", a)["date"] == day

    # Only the customer's own booking
    before = storage.get("calendar", a)
    assert bookings.cancel("+915550000000", a)["result"] == bookings.NOT_FOUND
    assert bookings.move(worker, "+915550000000", next_day, "13:00", a)["result"] == bookings.NOT_FOUND
    assert storage.get("calendar", a) == before

    # Move: the old time is free, the new one is not, and the reminders start again
    assert storage.claim("calendar", a, reminders.DAY_BEFORE)
    assert bookings.move(worker, PHONE, day, "13:00", a)["result"] == bookings.SAME_TIME
    res = bookings.move(worker, PHONE, next_day, "15:00", a, "Meena")
    assert res["result"] == bookings.MOVED and "13:00" in free(day) and "15:00" not in free(next_day)
    assert reminders.DAY_BEFORE not in storage.get("calendar", a)

    # A taken time: nothing changes. A 2 hour job can move by 1 hour, over its own old time
    b = book("13:00", 2)
    before = storage.get("calendar", b)
    assert bookings.move(worker, PHONE, next_day, "14:00", b)["result"] == bookings.SLOT_NOT_FREE
    assert bookings.move(worker, PHONE, "2020-01-01", "10:00", b)["result"] == bookings.SLOT_NOT_FREE
    assert bookings.move(worker, PHONE, "rubbish", "10:00", b)["result"] == bookings.SLOT_NOT_FREE
    assert storage.get("calendar", b) == before
    assert bookings.move(worker, PHONE, day, "14:00", b)["result"] == bookings.MOVED
    assert "13:00" in free(day) and "14:00" not in free(day) and "15:00" not in free(day)

    # Cancel: once, and the time is free again
    assert bookings.cancel(PHONE, b.lower())["result"] == bookings.CANCELLED and "15:00" in free(day)
    assert bookings.cancel(PHONE, b)["result"] == bookings.ALREADY_CANCELLED
    assert bookings.move(worker, PHONE, day, "16:00", b)["result"] == bookings.ALREADY_CANCELLED

    # The 2 hour rule, and finished jobs
    start = datetime.fromisoformat(storage.get("calendar", a)["start"])
    assert bookings.cancel(PHONE, a, now=start - timedelta(minutes=119))["result"] == bookings.TOO_LATE
    assert bookings.cancel(PHONE, a, now=start)["result"] == bookings.NOT_FOUND
    assert storage.get("calendar", a)["status"] == "booked"

    # The worker hears about every change, once, also after a network problem
    sent, broken = [], [True]

    def call(method, **params):
        if broken[0]:
            raise TimeoutError()
        sent.append(params)
    assert approvals.send_notices(call, "") == 0 and approvals.send_notices(call, "777") == 0
    broken[0] = False
    assert approvals.send_notices(call, "777") == 2 and approvals.send_notices(call, "777") == 0
    texts = "\n".join(p["text"] for p in sent)
    assert all(p["chat_id"] == "777" for p in sent) and "Meena" in texts and "BOOKING CANCELLED" in texts
    assert texts.count("BOOKING MOVED") == 2 and f"Pudhu neram: {bookings.when(start.isoformat())}" in texts
    assert bookings.cancel(PHONE, a, now=start - timedelta(hours=2))["result"] == bookings.CANCELLED
    assert approvals.send_notices(call, "777") == 1


def test_cancel_and_move():
    _reset_data()
    _check_bookings(json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8")))


def test_reminder_stops_after_cancel():
    """Also when the customer cancels while the reminders are being sent."""
    _reset_data()
    tz = workers.tz()
    now = datetime(2027, 1, 4, 18, 30, tzinfo=tz)
    for job_id in ("JOB-A", "JOB-B", "JOB-C"):
        storage.add("calendar", {"id": job_id, "date": "2027-01-05", "start": "2027-01-05T11:00:00+05:30",
                                 "end": "2027-01-05T12:00:00+05:30", "phone": PHONE, "service": "Fan",
                                 "address": "Adyar", "status": "booked"})
    assert bookings.cancel(PHONE, "JOB-A", now=now)["result"] == bookings.CANCELLED
    sent = []

    def send(chat_id, text):
        sent.append(text)
        bookings.cancel(PHONE, "JOB-C", now=now)
    assert reminders.send_due(send, now) == 1 and "JOB-B" in sent[0]
    assert reminders.send_due(send, now + timedelta(hours=16, minutes=1)) == 1 and "JOB-B" in sent[1]


def test_agent_never_claims_a_change_that_did_not_happen():
    """The whole turn, with a fake AI model."""
    _reset_data()
    worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
    with mock.patch.object(config, "GEMINI_API_KEY", "test"), mock.patch.object(agent_module.genai, "Client"):
        agent = agent_module.SaatchiAgent()

    def turn(message, *answers):
        """Each answer of the fake model is a text, or a list of (tool, arguments)."""
        steps = []
        for a in answers:
            calls = [] if isinstance(a, str) else [mock.Mock(args=args) for _, args in a]
            for c, (name, _) in zip(calls, [] if isinstance(a, str) else a):
                c.name = name
            content = agent_module.types.Content(role="model", parts=[agent_module.types.Part(text="x")])
            steps.append(mock.Mock(function_calls=calls, text=a if isinstance(a, str) else "",
                                   candidates=[mock.Mock(content=content)]))
        agent.client.models.generate_content = mock.Mock(side_effect=steps)
        return agent.handle_message(PHONE, message)

    day = _future_day(worker).isoformat()
    args = {"date": day, "start_time": "10:00", "service": "Fan", "address": "12 Main Road, Adyar", "items": ONE_FAN}
    assert "Labour Rs. 350" in turn("Fan evlo?", "Labour Rs. 350")
    assert "JOB-" in turn("Naalaiku 10 mani", [("book_job", args)]) and len(agent.new_jobs) == 1
    job = agent.new_jobs[0]

    def status():
        return storage.get("calendar", job)["status"]

    # The model only says it: the customer gets the real bookings
    for claim in ("Your booking is cancelled.", f"Done! {job} has been canceled", "Cancel pannitten!", "Booking cancel aagiduchu",
                  "Unga booking-a cancel pannidaren", "உங்கள் புக்கிங் ரத்து செய்யப்பட்டது", "Your booking has been moved to 5 PM",
                  "Reschedule pannitten", "Booking-a 5 PM-ku maathitten"):
        reply = turn("cancel pannunga", claim)
        assert job in reply and "maatramum pannala" in reply, (claim, reply)
    assert status() == "booked"
    # No claim: the reply is not touched
    for text in ("You can cancel up to 2 hours before.", "Bookings can be cancelled up to 2 hours before.",
                 "It has not been cancelled.", "Endha booking cancel pannanum?", "Cancel panna mudiyum", "Seri, sollunga"):
        assert turn("cancel panna mudiyuma?", text) == text

    # A database problem: no "cancelled", and nothing changed
    with mock.patch.object(storage, "change_if", side_effect=TimeoutError()):
        try:
            turn("cancel", [("cancel_booking", {"job_id": job})], "Your booking is cancelled")
            raise AssertionError("the error must reach telegram_bot.py")
        except TimeoutError:
            assert status() == "booked"

    # Moving to a time that is not free
    calendar_tool.book(worker, "+1234567890", day, "12:00", 1, "x", "y", "")
    move = {"job_id": job, "date": day, "start_time": "12:00"}
    assert "12:00 PM is taken" in turn("12 manikku maathunga", [("reschedule_booking", move)], "12:00 is taken")
    # The real move and cancel, in the customer's language, and still told when saving the chat fails
    reply = turn("Please move my booking to 3 PM", [("reschedule_booking", {**move, "start_time": "15:00"})])
    assert "Your booking is moved" in reply and "3:00 PM" in reply and "10:00 AM" in reply and agent.new_jobs == []
    assert CustomerMemory().load(PHONE)["jobs"][0]["time"] == "15:00"
    with mock.patch.object(agent.memory, "save", side_effect=TimeoutError()):
        assert "ரத்து செய்யப்பட்டது" in turn("என் புக்கிங்கை ரத்து செய்யுங்கள்", [("cancel_booking", {"job_id": job})])
    assert status() == "cancelled"
    assert turn("Is my booking cancelled or not?", f"Yes, {job} was cancelled.") == f"Yes, {job} was cancelled."
    assert CustomerMemory().load(PHONE)["jobs"][0]["status"] == "cancelled"  # corrected from the calendar

    # Less than 2 hours before: still booked, and the worker is asked once
    soon = datetime.now(workers.tz()) + timedelta(minutes=90)
    storage.add("calendar", {"id": "JOB-SOON", "date": soon.date().isoformat(), "start": soon.isoformat(),
                             "end": (soon + timedelta(hours=1)).isoformat(), "phone": PHONE, "service": "Fan",
                             "address": "Adyar", "status": "booked"})
    for _ in range(2):
        assert "still booked" in turn("Please cancel my fan booking", [("cancel_booking", {"job_id": "JOB-SOON"})])
    assert storage.get("calendar", "JOB-SOON")["status"] == "booked"
    tickets = [t for t in storage.all_docs("worker_inbox") if "JOB-SOON" in t["summary"]]
    assert len(tickets) == 1 and tickets[0]["kind"] == "change"


def _check_leave(worker):
    """Leave and the morning summary, on whichever storage is in use. Uses a week without other jobs."""
    tz = workers.tz()
    today = datetime.now(tz).date()
    d = _future_day(worker, 20)
    noon_before = datetime(d.year, d.month, d.day, 12, tzinfo=tz) - timedelta(days=1)
    sent = []

    def call(method, **params):
        sent.append((method, params))

    def say(text, sent_at=noon_before, user="777"):
        sent.clear()
        with mock.patch.object(telegram_bot, "call", call), mock.patch.object(telegram_bot, "WORKER_CHAT_ID", "777"):
            return telegram_bot.handle_command(user, user, text, "Ravi", sent_at)

    def slots():
        return calendar_tool.free_slots(worker, d.isoformat())["slots"]

    # A customer cannot block a day
    assert not say("naalaiku leave", user="555") and not sent and slots()

    # No jobs: blocked at once, no booking or move to that day, and undo
    assert say("naalaiku leave") and "leave pottachu" in sent[0][1]["text"] and str(d.day) in sent[0][1]["text"]
    assert slots() == [] and "on leave" in calendar_tool.free_slots(worker, d.isoformat())["reason"]
    res = calendar_tool.book(worker, PHONE, d.isoformat(), "10:00", 1, "Fan", "Adyar", "")
    assert not res["booked"] and "on leave" in res["reason"]
    assert say("naalaiku leave") and "munnadiye leave" in sent[0][1]["text"]
    assert say("naalaiku leave cancel") and "10:00" in slots()
    assert say("naalaiku leave cancel") and "podala" in sent[0][1]["text"]

    # A job is booked: warned first, nothing blocked until the button, and only the worker's tap counts
    storage.add("customers", {**CustomerMemory().load(PHONE), "name": "Meena"})
    job = calendar_tool.book(worker, PHONE, d.isoformat(), "10:00", 1, "Fan", "Adyar", "Bring ladder")["job_id"]
    assert say("நாளைக்கு லீவு") and job in sent[0][1]["text"] and "Meena" in sent[0][1]["text"]
    assert "11:00" in slots()
    move, yes, no = [b["callback_data"] for row in json.loads(sent[0][1]["reply_markup"])["inline_keyboard"] for b in row]

    def tap(data, allowed=True):
        sent.clear()
        query = {"id": "q", "data": data, "message": {"message_id": 5, "chat": {"id": 777}}}
        assert worker_day.is_leave_tap(query)
        worker_day.handle_tap(call, query, allowed)
        return [m for m, _ in sent]
    assert tap(yes, allowed=False) == ["answerCallbackQuery"] and slots()
    assert tap(no) == ["answerCallbackQuery", "editMessageText"] and slots()
    assert tap(yes) == ["answerCallbackQuery", "editMessageText"] and slots() == []
    assert job in sent[1][1]["text"] and storage.get("calendar", job)["status"] == "booked"
    assert tap(no) and "munnadiye" in sent[1][1]["text"] and slots() == []
    # Moving them was left out: the same words offer it again, without "leave only"
    assert say("naalaiku leave") and "munnadiye leave" in sent[0][1]["text"]
    assert [b["callback_data"] for row in json.loads(sent[0][1]["reply_markup"])["inline_keyboard"] for b in row] == [move, no]
    other = bookings.cancel(PHONE, job)["event"]
    _check_moved_by_leave(worker, d, say, tap, move)
    storage.update("calendar", {**other, "status": "booked"})  # for the summary below
    assert "mudinjiduchu" in (tap(f"{worker_day.BLOCK}:2020-01-01") and sent[1][1]["text"])
    assert not worker_day.is_leave(date(2020, 1, 1))

    # Not clear: nothing changes. Not about leave: goes on to the normal conversation
    before = storage.all_docs("worker_days")
    for text in ("leave", "Friday leave", "innaiku naalaiku leave", "naalaiku leave podalama?"):
        assert say(text) and "endha maatramum pannala" in sent[0][1]["text"], text
    assert say("naalaiku leave", datetime(2020, 1, 1, tzinfo=tz)) and "endha maatramum" in sent[0][1]["text"]  # too old
    for text in ("naalaiku job irukka", "leave it, tomorrow is fine", "hello"):
        assert not say(text) and not sent, text
    assert storage.all_docs("worker_days") == before

    # The summary: once, from 7 AM, tried again after a network problem
    def at(hour, minute=0):
        return datetime(d.year, d.month, d.day, hour, minute, tzinfo=tz)
    texts, broken = [], [True]

    def send(chat_id, text):
        if broken[0]:
            raise TimeoutError()
        texts.append((chat_id, text))
    assert not worker_day.send_summary(send, "777", at(6, 59)) and not worker_day.send_summary(send, "", at(7))
    try:
        worker_day.send_summary(send, "777", at(7))
        raise AssertionError("the error must reach the loop")
    except TimeoutError:
        broken[0] = False
    assert worker_day.send_summary(send, "777", at(7, 1)) and not worker_day.send_summary(send, "777", at(7, 2))
    assert len(texts) == 1 and texts[0][0] == "777"
    text = texts[0][1]
    assert all(w in text for w in (job, "10:00 AM", "Meena", "Adyar", "Bring ladder", "neenga leave")), text
    assert worker_day.is_leave(d)  # sending the summary keeps the leave


def _check_moved_by_leave(worker, d, say, tap, move):
    """Two jobs on the leave day: each gets a new time on a later day, and each customer hears it once."""
    _set = worker_day._set_leave
    _set(d, False)
    jobs = [calendar_tool.book(worker, phone, d.isoformat(), at, 1, "Fan", "Adyar", "")["job_id"] for phone, at in ((PHONE, "10:00"), ("+91999", "15:00"))]
    next_day = d + timedelta(days=1)
    while next_day.strftime("%a") not in worker["working_hours"]["days"]:
        next_day += timedelta(days=1)
    calendar_tool.book(worker, "+91998", next_day.isoformat(), "10:00", 1, "Fan", "Adyar", "")  # this time is taken
    storage.add("customers", {**CustomerMemory().load("+91999"), "language": "tamil"})
    for job in jobs:
        assert storage.claim("calendar", job, reminders.WORKER_HOUR_BEFORE)
    assert say("Naalaiku leave, ellaa booking-aiyum move pannu") and storage.get("calendar", jobs[0])["date"] == d.isoformat()  # asks first
    tap(move, allowed=False)
    assert storage.get("calendar", jobs[0])["date"] == d.isoformat() and not worker_day.is_leave(d)
    tap(move)
    a, b = (storage.get("calendar", j) for j in jobs)
    assert worker_day.is_leave(d) and a["start"][:16] in (f"{next_day}T09:00", f"{next_day}T11:00") and b["start"][:16] == f"{next_day}T15:00", (a, b)
    assert reminders.WORKER_HOUR_BEFORE not in a and not worker_jobs.to_come(day=d)
    tap(move)  # again: nothing more happens
    assert storage.get("calendar", jobs[0]) == a

    sent, broken = [], [True]

    def call(method, **p):
        if broken[0]:
            raise TimeoutError()
        sent.append((p["chat_id"], p["text"]))
    assert worker_jobs.send_customer_notices(call, "777") == 0
    broken[0] = False
    assert worker_jobs.send_customer_notices(call, "777") == 2 and worker_jobs.send_customer_notices(call, "777") == 0
    to = dict(sent)
    assert set(to) == {PHONE[1:], "91999"} and bookings.when(a["start"]) in to[PHONE[1:]] and "மாற்றப்பட்டது" in to["91999"]
    assert CustomerMemory().load("+91999")["turns"][-1]["text"] == to["91999"]
    # No free day at all: it stays, and the worker is told
    with mock.patch.object(worker_jobs, "next_free", lambda *_: None):
        moved, left = worker_jobs.move_day(worker, next_day)
    assert not moved and len(left) == 3 and "maatha mudiyala" in worker_jobs.moved_text(moved, left)
    for e in left:
        storage.update("calendar", {**e, "status": "cancelled"})


def test_worker_rejects_a_booking():
    _reset_data()
    bot = _Bot()
    worker, day = bot.agent.worker, None
    day = _future_day(worker).isoformat()
    customer = 55500601
    storage.add("customers", {**CustomerMemory().load(f"+{customer}"), "name": "Meena", "language": "english"})

    def book(at="10:00"):
        job = calendar_tool.book(worker, f"+{customer}", day, at, 1, "Fan", "12 Main Road, Adyar", "")["job_id"]
        bot.calls = []
        with mock.patch.multiple(telegram_bot, call=bot.call, TOKEN="x", WORKER_CHAT_ID="777"):
            telegram_bot.notify_worker("Fan", [job])
        return job, bot.buttons()["❌ Vara mudiyaadhu"]

    # The alert has the button. Only the worker can use it, and it changes nothing by itself
    job, ask = book()
    for user, chat in ((customer, customer), (customer, 777), (777, customer)):
        assert not bot.tap(ask, user, chat) and "Worker mattum" in bot.note()
    (to, question), = bot.tap(ask)
    buttons = bot.buttons()
    assert to == "777" and "Meena" in question and "12 Main Road" in question and len(buttons) == 3
    assert all(len(f"{'k' * 20}~{data}".encode()) <= 64 for data in buttons.values())  # the limit of Telegram
    move, cancel, keep = buttons.values()
    assert not bot.tap(cancel, customer) and not bot.tap(keep) and storage.get("calendar", job)["status"] == "booked"

    # Cancel: the time is free, the customer hears it at once, in their language, once
    (to, text), = bot.tap(cancel)
    assert to == str(customer) and "Ravi Kumar cannot come" in text and "cancelled" in text and job in text
    event = storage.get("calendar", job)
    assert event["status"] == "cancelled" and event["cancelled_by"] == "worker" and "10:00" in calendar_tool.free_slots(worker, day)["slots"]
    assert not bot.tap(cancel) and not bot.tap(move) and not bot.tap(ask) and "ippo illa" in bot.note()

    # Move, to exactly the time on the button
    job, ask = book()
    bot.tap(ask)
    label, move = next(iter(bot.buttons().items()))
    (to, text), = bot.tap(move)
    event = storage.get("calendar", job)
    assert to == str(customer) and "Old time" in text and bookings.when(event["start"]) in text and bookings.when(event["start"]) in label
    assert event["start"][:10] > day and event["start"][11:16] == "10:00"

    # The customer moved it after the worker saw it: an old button changes nothing
    other, ask = book("13:00")
    bot.tap(ask)
    old = list(bot.buttons().values())
    assert bookings.move(worker, f"+{customer}", day, "15:00", other)["result"] == bookings.MOVED
    bot.say(777, "/summary")
    for data in old:
        assert not bot.tap(data) and storage.get("calendar", other)["start"][11:16] == "15:00"

    # The time on the button was booked meanwhile: nothing changes
    (_, _), = bot.tap(ask)
    move = next(iter(bot.buttons().values()))
    to = datetime.strptime(move[-10:], "%y%m%d%H%M")
    assert calendar_tool.book(worker, "+1", to.strftime("%Y-%m-%d"), to.strftime("%H:%M"), 1, "Fan", "Adyar", "")["booked"]
    assert not bot.tap(move) and storage.get("calendar", other)["start"][11:16] == "15:00"

    # /reject: a list, one job, a wrong ID. A customer is refused
    assert other in bot.say(777, "/reject")[0][1] and f"❌ {other} vara mudiyaadhu" in bot.buttons()
    assert "Enna pannalaam" in bot.say(777, f"/reject {other.lower()}")[0][1]
    assert "illa" in bot.say(777, "/reject JOB-NONE")[0][1] and "only Ravi" in bot.say(customer, f"/reject {other}")[0][1]

    # The customer blocked the bot: the worker is told to call
    bot.tap(ask)
    cancel = bot.buttons()["❌ Booking cancel pannu"]
    bot.errors = {str(customer): urllib.error.HTTPError("", 403, "", None, None)}
    (to, text), = bot.tap(cancel)
    assert to == "777" and "neradiya sollunga" in text and other in text


def test_worker_reminders():
    _reset_data()
    tz = workers.tz()

    def at(day, hour, minute=0):
        return datetime(2027, 1, day, hour, minute, tzinfo=tz)

    def job(job_id, hour, **extra):
        storage.add("calendar", {"id": job_id, "date": "2027-01-05", "start": at(5, hour).isoformat(), "end": at(5, hour + 1).isoformat(),
                                 "phone": PHONE, "service": "Fan", "address": "12 Main Road, Adyar", "status": "booked", **extra})
    sent, broken = [], [True]

    def send(chat_id, text, buttons=""):
        if broken[0]:
            raise TimeoutError()
        sent.append((chat_id, text, buttons))
    job("JOB-B", 15)
    job("JOB-A", 11)
    job("JOB-GONE", 13, status="cancelled")
    assert reminders.send_worker_due(send, "", at(4, 18)) == 0
    try:
        reminders.send_worker_due(send, "777", at(4, 18))
        raise AssertionError("the error must reach the loop")
    except TimeoutError:
        broken[0] = False
    assert reminders.send_worker_due(send, "777", at(4, 17, 59)) == 0
    assert reminders.send_worker_due(send, "777", at(4, 18, 1)) == 1 and reminders.send_worker_due(send, "777", at(4, 18, 2)) == 0
    chat, text, buttons = sent[0]
    assert chat == "777" and "2 job" in text and text.index("JOB-A") < text.index("JOB-B") and "JOB-GONE" not in text
    assert "query=12%20Main%20Road%2C%20Adyar" in text and "JOB-A" in buttons
    job("JOB-NEW", 17, booked_at=at(4, 19).isoformat())  # its own alert just came
    assert reminders.send_worker_due(send, "777", at(4, 19, 1)) == 0 and reminders.send_worker_due(send, "777", at(5, 9, 59)) == 0

    broken[0] = True
    assert reminders.send_worker_due(send, "777", at(5, 10)) == 0  # no connection
    broken[0] = False
    assert reminders.send_worker_due(send, "777", at(5, 10, 1)) == 1 and reminders.send_worker_due(send, "777", at(5, 10, 2)) == 0
    assert "11:00 AM" in sent[1][1] and "JOB-A" in sent[1][1]
    assert reminders.send_due(lambda *_: None, at(5, 10, 3)) == 1  # the customer's own reminder is separate
    # Finished early: no reminder
    storage.add("work_records", {"job_id": "JOB-B", "status": "verified"})
    assert reminders.send_worker_due(send, "777", at(5, 14)) == 0


def test_summary_inquiries_and_payments():
    _reset_data()
    (config.DATA_DIR / "work_records.json").unlink()
    now = datetime(2027, 3, 1, 7, tzinfo=workers.tz())

    def customer(n, name, text, hours_ago):
        at = (now - timedelta(hours=hours_ago)).isoformat(timespec="seconds")
        storage.add("customers", {**CustomerMemory().load(f"+{n}"), "name": name, "turns": [
            {"role": "user", "text": text, "at": at}, {"role": "assistant", "text": "ok?", "at": at}]})
    plain = worker_day.summary_text(now.date(), now, "777")
    assert "inquiries" not in plain and "payment" not in plain
    customer(1, "Asha", "Fan repair evlo?", 5)
    customer(2, "Old", "Long ago", 30)
    customer(3, "Booked", "Book pannunga", 5)
    customer(777, "Ravi", "testing", 5)
    storage.add("calendar", {"id": "JOB-X", "date": "2027-03-04", "start": "2027-03-04T09:00:00+05:30", "end": "2027-03-04T10:00:00+05:30",
                             "phone": "+3", "service": "Fan", "address": "Adyar", "status": "booked"})
    for n, extra in enumerate(({"status": "verified"}, {"status": "verified", "customer_says_paid": True}, {"status": "awaiting_confirmation"},
                               {"status": "closed", "paid": True}, {"status": "verified", "test": True})):
        storage.add("work_records", {"job_id": f"JOB-P{n}", "customer_name": "Asha", "service": "Fan", "amount": 500, "paid": False, **extra})
    storage.add("worker_inbox", {"id": "t", "kind": "job", "summary": "Rewiring", "customer_name": "Devi", "at": (now - timedelta(days=2)).isoformat()})
    text = worker_day.summary_text(now.date(), now, "777")
    assert "Pudhu inquiries, innum book pannala (1)" in text and "Asha" in text and "Fan repair evlo?" in text
    assert "Long ago" not in text and "Book pannunga" not in text and "testing" not in text and "Devi: Rewiring" in text
    assert "₹1000 (2 job)" in text and "sonnaanga" in text and "CONFIRM pannala (1 job)" in text and "JOB-P3" not in text and "JOB-P4" not in text
    for n in range(40):
        customer(1000 + n, "N" * 200, "long words " * 50, 1)
        storage.add("work_records", {"job_id": f"JOB-Q{n}", "customer_name": "C" * 300, "service": "S" * 300, "amount": 500, "status": "verified"})
    text = worker_day.summary_text(now.date(), now, "777")
    assert len(text) <= 4096 and "Innum 36 per" in text
    with mock.patch.multiple(telegram_bot, call=lambda m, **p: answers.append(p["text"]), WORKER_CHAT_ID="777"):
        answers = []
        telegram_bot.handle_command("777", "777", "/summary", "Ravi")
    assert len(answers) == 1 and len(answers[0]) <= 4096


def test_work_entry():
    """Voice note -> what the AI model read -> the worker's OK -> the customer is asked to confirm."""
    _reset_data()
    (config.DATA_DIR / "work_records.json").unlink()
    bot, customer, tz = _Bot(), 55500701, workers.tz()
    start = (datetime.now(tz) - timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)

    def job(job_id, user, name, service):
        storage.add("calendar", {"id": job_id, "date": start.date().isoformat(), "start": start.isoformat(), "end": (start + timedelta(hours=1)).isoformat(),
                                 "phone": f"+{user}", "service": service, "address": "Adyar", "status": "booked"})
        storage.add("customers", {**CustomerMemory().load(f"+{user}"), "name": name, "language": "english",
                                  "jobs": [{"job_id": job_id, "service": service, "address": "Adyar"}]})
    prompts, answer = [], {}

    def ask(prompt):
        prompts.append(prompt)
        if isinstance(answer["is"], Exception):
            raise answer["is"]
        return answer["is"] if isinstance(answer["is"], str) else json.dumps(answer["is"])

    def reads(job_id="", amount=None, notes="", work_done=True):
        answer["is"] = {"work_done": work_done, "job_id": job_id, "amount": amount, "notes": notes}

    with mock.patch.object(telegram_bot, "ask_model", lambda client: ask):
        reads()
        assert "edhuvum illa" in bot.say(777, "velai mudinjadhu 700")[0][1] and not prompts  # no open job
        job("JOB-AAA111", customer, "Meena", "Fan repair")
        job("JOB-BBB222", 55500702, "Kumar", "Switch")

        # A voice note. Nothing is saved before the tap, and only the worker can tap
        bot.voice = "Meena veetla fan velai mudinjidhu, ezhunooru rupees"
        reads("job-aaa111", 700, "Repaired the fan")
        (to, shown), = bot.say(777)
        assert to == "777" and all(w in shown for w in ("JOB-AAA111", "Meena", "Repaired the fan", "₹700")) and "JOB-BBB222" in prompts[-1]
        buttons = bot.buttons()
        for user, chat in ((customer, customer), (customer, 777), (777, customer)):
            assert not bot.tap(buttons["✅ Sari, anuppu"], user, chat)
        assert not storage.all_docs("work_records")
        sent = bot.tap(buttons["✅ Sari, anuppu"])
        assert sent[0][0] == str(customer) and "CONFIRM" in sent[0][1] and "Repaired the fan" in sent[0][1] and sent[1][0] == "777"
        record = storage.get("work_records", "JOB-AAA111")
        assert record["amount"] == 700 and record["status"] == "awaiting_confirmation" and record["customer_chat_id"] == str(customer)
        assert not bot.tap(buttons["✅ Sari, anuppu"]) and "already" in bot.note()
        with mock.patch.object(telegram_bot, "send_pdf"):
            assert any("verified" in t for _, t in bot.say(customer, "CONFIRM"))

        # Job not clear, amount missing, then a correction. A job that is finished is never offered
        job("JOB-CCC333", 55500703, "Devi", "Light")
        reads("JOB-AAA111", None, "")  # not open any more
        assert "Endha job" in bot.say(777, "velai mudichiten")[0][1]
        names = bot.buttons()
        assert len(names) == 3 and not any("Meena" in n for n in names)
        pick = next(d for n, d in names.items() if "Devi" in n)
        assert "amount evlo" in bot.tap(pick)[0][1]
        count = len(prompts)
        assert "₹1200" in bot.say(777, "Rs 1,200")[0][1] and len(prompts) == count  # a number needs no model
        assert not bot.tap(bot.buttons()["✏️ Maathanum"])[1:]
        reads("JOB-CCC333", 900, "Fitted a light")
        (_, shown), = bot.say(777, "illa, amount 900")
        assert "₹900" in shown and "Fitted a light" in shown and "Devi" in shown
        drop = bot.buttons()
        assert not bot.tap(drop["❌ Vendaam"]) and not bot.tap(drop["✅ Sari, anuppu"])
        assert not storage.get("work_records", "JOB-CCC333")

        # While the amount is asked, commands and leave still work, and after an hour the question is forgotten
        reads("JOB-CCC333", None, "x")
        bot.say(777, "Devi velai mudinjadhu")
        assert "SUMMARY" in bot.say(777, "/summary")[0][1] and "leave" in bot.say(777, "naalaiku leave")[0][1]
        late = bot.say(777, "700", date=int(datetime.now().timestamp()) + 3700)
        assert "VELAI ENTRY" not in str(late)

        # /done came first: the old buttons save nothing
        reads("JOB-CCC333", 900, "x")
        bot.say(777, "Devi velai mudinjadhu 900")
        save = bot.buttons()["✅ Sari, anuppu"]
        bot.say(777, "/done JOB-CCC333 800 light")
        assert not bot.tap(save) and storage.get("work_records", "JOB-CCC333")["amount"] == 800

        # Model down or talking nonsense: only what is certain is used. One open job left
        for bad in (TimeoutError(), "rubbish", "[]", '{"work_done": "yes"}'):
            answer["is"] = bad
            shown = bot.say(777, "switch velai mudinjadhu 350 rupees")[0][1]
            if bad == '{"work_done": "yes"}':
                assert "VELAI ENTRY" not in shown
            else:
                assert "JOB-BBB222" in shown and "₹350" in shown, (bad, shown)
        for amount in (0, -5, 1e12, "abc", 70.5, True and "1e999"):
            reads("JOB-BBB222", amount, "x")
            assert "amount evlo" in bot.say(777, "switch velai mudinjadhu")[0][1], amount
            bot.tap(bot.buttons()["❌ Vendaam"])

        # Not about finished work, and the same words from a customer: normal conversation
        reads(work_done=False)
        bot.voice = "naalaiku enna velai irukku"
        assert "VELAI" not in str(bot.say(777)) and "📝" not in str(bot.calls)
        count = len(prompts)
        bot.say(777, "velai mudinjadha?")
        bot.say(customer, "velai mudinjadhu 700")
        assert len(prompts) == count


def test_work_entry_for_another_worker():
    """Kumar's voice note is about Kumar's jobs only, also through his marked buttons."""
    _reset_data()
    bot, now = _Bot(), datetime.now(workers.tz())
    event = {"date": now.date().isoformat(), "start": now.isoformat(), "end": now.isoformat(), "service": "Tap", "address": "Adyar", "status": "booked"}
    storage.add("calendar", {**event, "id": "JOB-RAVI01", "phone": "+1"})
    storage.add("workers", KUMAR)
    with workers.acting_for("kumar"):
        storage.add("calendar", {**event, "id": "JOB-KUM001", "phone": "+55500801"})
        storage.add("customers", {**CustomerMemory().load("+55500801"), "name": "Asha", "jobs": [{"job_id": "JOB-KUM001", "service": "Tap"}]})
    prompts = []
    storage.outside = None
    try:
        with mock.patch.object(telegram_bot, "ask_model", lambda client: lambda p: prompts.append(p) or json.dumps(
                {"work_done": True, "job_id": "JOB-RAVI01", "amount": 250, "notes": "Fixed the tap"})):
            shown = bot.say(888)[0][1]
            assert "JOB-KUM001" in shown and "JOB-RAVI01" not in prompts[0]
            markup = next(p["reply_markup"] for _, chat, p in bot.calls if chat == "888")
            save = json.loads(markup)["inline_keyboard"][0][0]["callback_data"]
            save = f"kumar~{save}"  # as routing.prepare() does
            assert not bot.tap(save, 777) and bot.tap(save, 888)[0][0] == "55500801"
        with workers.acting_for("kumar"):
            assert storage.get("work_records", "JOB-KUM001")["amount"] == 250
        with workers.acting_for("ravi"):
            assert not storage.get("work_records", "JOB-KUM001")
    finally:
        storage.outside = workers.RAVI


def test_leave_and_summary():
    _reset_data()
    _check_leave(json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8")))

    day = date(2027, 3, 1)
    assert "job edhuvum book aagala" in worker_day.summary_text(day)
    for job_id, hour, status in (("JOB-LATER", 15, "booked"), ("JOB-FIRST", 9, "booked"), ("JOB-GONE", 11, "cancelled")):
        storage.add("calendar", {"id": job_id, "date": "2027-03-01", "start": f"2027-03-01T{hour:02}:00:00+05:30",
                                 "end": f"2027-03-01T{hour + 1:02}:00:00+05:30", "phone": "+555", "service": "Fan",
                                 "address": "Adyar", "status": status})
    text = worker_day.summary_text(day)
    assert "2 job" in text and text.index("JOB-FIRST") < text.index("JOB-LATER") and "JOB-GONE" not in text


def test_leave_words():
    tz = workers.tz()
    sent_at = datetime(2026, 12, 31, 23, 50, tzinfo=tz)
    for text, action, day in (
            ("naalaiku leave", "block", "2027-01-01"), ("Naalaikku naan leave.", "block", "2027-01-01"),
            ("Nalaiku leave", "block", "2027-01-01"), ("tomorrow leave", "block", "2027-01-01"),
            ("நாளைக்கு லீவு", "block", "2027-01-01"), ("நாளைக்கு லீவ்.", "block", "2027-01-01"),
            ("நாளை விடுமுறை", "block", "2027-01-01"), ("innaiku leave", "block", "2026-12-31"),
            ("naalai marunaal leave", "block", "2027-01-02"), ("நாளை மறுநாள் லீவு", "block", "2027-01-02"),
            ("day after tomorrow leave", "block", "2027-01-02"), ("naalaiku leave cancel", "undo", "2027-01-01"),
            ("naalaiku leave illa", "undo", "2027-01-01"), ("நாளைக்கு லீவு வேண்டாம்", "undo", "2027-01-01"),
            ("naalaiku leave cancel pannunga", "undo", "2027-01-01"), ("cancel tomorrow leave", "undo", "2027-01-01")):
        assert worker_day.parse_leave(text, sent_at) == (action, date.fromisoformat(day)), (
            text, worker_day.parse_leave(text, sent_at))
    # The server clock is UTC: 19:00 UTC is already the next day in Chennai
    utc = datetime(2026, 12, 31, 19, 0, tzinfo=timezone.utc)
    assert worker_day.parse_leave("naalaiku leave", utc) == ("block", date(2027, 1, 2))


def test_leave_by_voice_through_the_bot_loop():
    """A real turn of the bot: voice note -> transcript -> leave, for the worker only."""
    _reset_data()
    now = datetime.now(workers.tz())
    tomorrow = now.date() + timedelta(days=1)

    def run(user):
        sent, polls = [], []

        def call(method, **params):
            if method == "getUpdates":
                polls.append(1)
                if len(polls) > 1:
                    raise KeyboardInterrupt
                return {"result": [{"update_id": 1, "message": {
                    "chat": {"id": user}, "from": {"id": user}, "date": int(now.timestamp()), "voice": {"file_id": "f"}}}]}
            sent.append(params.get("text"))
            return {"result": {}}
        fake = mock.MagicMock()
        fake.return_value.worker, fake.return_value.new_jobs = {"name": "Ravi"}, []
        fake.return_value.handle_message.return_value = "AI reply"
        with mock.patch.multiple(telegram_bot, call=call, TOKEN="x", WORKER_CHAT_ID="777", SaatchiAgent=fake,
                                 genai=mock.MagicMock(), transcribe_voice=lambda *a: "நாளைக்கு லீவு"), \
                mock.patch.object(reminders, "run_forever"):
            try:
                telegram_bot.main()
            except KeyboardInterrupt:
                pass
        return sent
    assert run(555) == ["AI reply"] and not worker_day.is_leave(tomorrow)
    assert "leave pottachu" in run(777)[0] and worker_day.is_leave(tomorrow)


def test_past_jobs_are_not_upcoming():
    """A job from an earlier day that was never closed with /done stays "booked" in the calendar."""
    _reset_data()
    worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
    now = datetime.now(workers.tz())

    def job(job_id, start, service, status="booked"):
        storage.add("calendar", {"id": job_id, "date": start.date().isoformat(), "start": start.isoformat(),
                                 "end": (start + timedelta(hours=1)).isoformat(), "phone": PHONE, "service": service,
                                 "address": "Adyar", "status": status})
    job("JOB-PAST", now - timedelta(days=2), "Switch board")
    job("JOB-PASTDONE", now - timedelta(days=3), "Tube light")
    job("JOB-PASTGONE", now - timedelta(days=4), "Geyser", "cancelled")
    job("JOB-STARTED", now - timedelta(minutes=5), "Inverter")
    job("JOB-EARLY", now + timedelta(days=4), "MCB")  # finished before its date
    for job_id in ("JOB-PASTDONE", "JOB-EARLY"):
        storage.add("work_records", {"job_id": job_id, "customer_chat_id": "1", "status": "closed"})

    def memory():
        record = CustomerMemory().load(PHONE)
        bookings.sync_jobs(record)
        return record, context._memory_block(record)

    record, block = memory()
    assert "Upcoming bookings:\n  none" in block, block
    job("JOB-NEXT", now + timedelta(days=5), "Ceiling fan")
    record, block = memory()
    upcoming, earlier = block.split("Earlier jobs")
    assert "JOB-NEXT" in upcoming and upcoming.count("JOB-") == 1, block
    assert "Switch board (over)" in earlier and "booked" not in earlier and "JOB-PAST " not in earlier
    assert "Geyser (cancelled)" in earlier
    assert [e["id"] for e in bookings.upcoming(PHONE)] == ["JOB-NEXT"]

    # No new times, no cancel and no move for a past job
    before = storage.all_docs("calendar")
    runner = ToolRunner(worker, record)
    day = _future_day(worker, 10).isoformat()
    for job_id in ("JOB-PAST", "JOB-STARTED", "JOB-EARLY"):
        for name, args in (("get_free_slots", {"date": day}), ("cancel_booking", {}),
                           ("reschedule_booking", {"date": day, "start_time": "10:00"})):
            res = runner.run(name, {"job_id": job_id, **args})
            assert "slots" not in res and [b["job_id"] for b in res["upcoming_bookings"]] == ["JOB-NEXT"], (name, res)
    assert not runner.replies and storage.all_docs("calendar") == before
    assert runner.run("get_free_slots", {"date": day, "job_id": "JOB-NEXT"})["slots"]
    # The booking list that code writes itself
    assert "JOB-PAST" not in bookings.checked_reply("Your booking is cancelled", PHONE, "english")

    # The worker sees it in the morning summary until /done, and nothing was changed by that
    today = now.date()
    text = worker_day.summary_text(today)
    old = text.split("Mudikkaadha pazhaya jobs")[1]
    assert "JOB-PAST -" in old and "/done JOB-PAST" in old, text
    assert not any(j in old for j in ("JOB-PASTDONE", "JOB-PASTGONE", "JOB-NEXT", "JOB-EARLY"))
    assert "JOB-STARTED" not in worker_day.summary_text((now - timedelta(minutes=5)).date()).split("pazhaya jobs")[1]
    assert storage.all_docs("calendar") == before
    CustomerMemory().save(memory()[0])
    post_job.create_work_record("JOB-PAST", 700, "ok")
    assert "pazhaya jobs" not in worker_day.summary_text((now - timedelta(minutes=5)).date())

    # Very many of them still fit in one Telegram message
    post_job.create_work_record("JOB-STARTED", 700, "ok")  # just after midnight it is an old job
    for n in range(40):
        job(f"JOB-X{n:03}", now - timedelta(days=60 - n), "Long service name " * 20)
        job(f"JOB-NOW{n:03}", now.replace(hour=12), "Long service name " * 20)
    text = worker_day.summary_text(today)
    assert len(text) <= 4000 and "Innum 30 job" in text and "/done JOB-X000" in text


def test_notdone():
    """/notdone closes a past job that never happened: worker only, silent for the customer, not a verified job."""
    _reset_data()
    now = datetime.now(workers.tz())
    for job_id, days in (("JOB-PAST", -2), ("JOB-PAST2", -2), ("JOB-DONE", -2), ("JOB-NEXT", 5)):
        start = now + timedelta(days=days)
        storage.add("calendar", {"id": job_id, "date": start.date().isoformat(), "start": start.isoformat(),
                                 "end": (start + timedelta(hours=1)).isoformat(), "phone": "+555", "service": "Fan",
                                 "address": "Adyar", "status": "booked"})
    storage.add("calendar", {**storage.get("calendar", "JOB-PAST"), "id": "JOB-GONE", "status": "cancelled"})
    storage.add("work_records", {"job_id": "JOB-DONE", "customer_chat_id": "555", "status": "awaiting_confirmation"})
    sent = []

    def say(text, user="777"):
        sent.clear()
        with mock.patch.object(telegram_bot, "WORKER_CHAT_ID", "777"), mock.patch.object(
                telegram_bot, "call", lambda method, **p: sent.append((p["chat_id"], p["text"]))):
            assert telegram_bot.handle_command(user, user, text, "Ravi"), text
        assert len(sent) == 1 and sent[0][0] == user, sent  # nobody else ever gets a message
        return sent[0][1]

    # Refused, with nothing changed: a customer, future, finished, cancelled and unknown jobs
    before, records, stats = storage.all_docs("calendar"), storage.all_docs("work_records"), post_job.get_profile_stats()
    assert "Ravi mattum" in say("/notdone JOB-PAST", user="555")
    reply = say("/notdone JOB-NEXT")
    assert "/reject JOB-" in reply and "varapora" in reply
    assert "/done pottachu" in say("/notdone JOB-DONE") and "cancel aagiduchu" in say("/notdone JOB-GONE")
    assert "kedaikala" in say("/notdone JOB-NONE") and "Format" in say("/notdone")
    assert storage.all_docs("calendar") == before

    # Closed, and the record is kept
    assert "/notdone JOB-PAST" in worker_day.summary_text(now.date())
    assert "close pannitten" in say("/notdone@SaatchiBot job-past customer illa")
    event = storage.get("calendar", "JOB-PAST")
    assert event["status"] == "not_done" and event["not_done_note"] == "customer illa" and event["service"] == "Fan"
    assert len(storage.all_docs("calendar")) == len(before) and "munnadiye" in say("/notdone JOB-PAST")
    text = worker_day.summary_text(now.date())
    assert "JOB-PAST2" in text and "JOB-PAST " not in text and "JOB-PAST\n" not in text
    assert storage.all_docs("work_records") == records and post_job.get_profile_stats() == stats

    record = CustomerMemory().load("+555")
    bookings.sync_jobs(record)
    assert context._memory_block(record).count("did not happen") == 1
    assert bookings.cancel("+555", "JOB-PAST")["result"] == bookings.NOT_FOUND
    assert reminders.send_due(lambda *a: sent.append(a), now) == 0


def test_invoice_upi_id():
    """The UPI ID comes only from the UPI_ID environment variable. Without it there is no QR and no UPI ID."""
    assert config.valid_upi_id(" ravi.k-1@okaxis ") == "ravi.k-1@okaxis"
    for wrong in ("", "  ", "ravi", "ravi@", "@okaxis", "ravi@ok axis", "ravi@okaxis&am=1", "9876543210"):
        assert config.valid_upi_id(wrong) == "", wrong

    class Canvas(post_job.canvas.Canvas):
        def drawString(self, x, y, text, *args, **kwargs):
            drawn.append(text)
            return super().drawString(x, y, text, *args, **kwargs)

        def drawImage(self, image, *args, **kwargs):
            drawn.append("QR")
            return super().drawImage(image, *args, **kwargs)

    for upi_id in ("", "ravi@okaxis"):
        _reset_data()
        drawn, codes, sent = [], [], []
        make = post_job.qrcode.make
        storage.add("customers", {**CustomerMemory().load("+555"), "jobs": [{"job_id": "JOB-A", "service": "Fan"}]})
        with mock.patch.object(config, "UPI_ID", upi_id), mock.patch.object(post_job.canvas, "Canvas", Canvas), \
                mock.patch.object(post_job.qrcode, "make", lambda uri: codes.append(uri) or make(uri)), \
                mock.patch.object(telegram_bot, "WORKER_CHAT_ID", "777"), \
                mock.patch.object(telegram_bot, "call", lambda method, **p: sent.append(p["text"])):
            assert telegram_bot.handle_command("777", "777", "/done JOB-A 700 ok", "Ravi")
            handled, message, pdf = post_job.handle_customer_post_job_reply("555", "CONFIRM")
        assert handled and pdf.read_bytes().startswith(b"%PDF") and "700" in message and "PAID" in message
        everything = " ".join([message, *drawn, *sent])
        assert "okicici" not in everything
        if upi_id:
            assert codes == ["upi://pay?pa=ravi@okaxis&pn=Ravi%20Kumar&am=700&cu=INR&tn=JOB-A"], codes
            assert "QR" in drawn and "UPI ID: ravi@okaxis" in message and "Pay via UPI ID: ravi@okaxis" in drawn
            assert "QR" in sent[0]
        else:
            assert not codes and "QR" not in everything and "UPI" not in everything, everything
            assert not list(post_job.INVOICES_DIR.glob("QR-*")) and "neradiya" in message


def _check_storage():
    for key in ("a1", "b2"):
        storage.add("join_forms", {"id": key})
    storage.delete("join_forms", "a1"); storage.delete("join_forms", "a1")
    assert [d["id"] for d in storage.all_docs("join_forms")] == ["b2"]
    """Booking -> work record -> CONFIRM -> PAID -> rating, reading everything back from storage."""
    worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
    assert [r["job_id"] for r in storage.all_docs("work_records")] == ["JOB-OLD001"]
    stats = post_job.get_profile_stats()
    assert stats["verified_count"] == 1 and stats["avg_rating"] is None and stats["review_count"] == 0

    memory = CustomerMemory()
    record = memory.load("+919000000009")
    record["name"] = "Meena"
    record["turns"].append({**PRICE_SHOWN, "at": datetime.now(workers.tz()).isoformat()})
    runner = ToolRunner(worker, record)
    d = date.today() + timedelta(days=7)
    while d.strftime("%a") not in worker["working_hours"]["days"]:
        d += timedelta(days=1)
    job = runner.run("book_job", {"date": d.isoformat(), "start_time": "10:00", "service": "Fan", "address": "12 Main Road, Adyar",
                                  "items": ONE_FAN})
    res = runner.run("escalate_to_worker", {"kind": "job", "reason": "Above limit", "summary": "15 fans",
                                            "items": [{"service_key": "fan_install", "quantity": 15}]})
    assert res["sent_to_worker"], res
    memory.save(record)
    memory.save(memory.load("+919000000009"))
    assert memory.load("+919000000009")["name"] == "Meena"
    assert storage.all_docs("calendar")[-1]["id"] == job["job_id"]
    assert storage.all_docs("worker_inbox")[-1]["customer_name"] == "Meena"

    _check_approval(worker, memory)

    rec, _ = post_job.create_work_record(job["job_id"], 350, "done")
    assert (rec["customer_chat_id"], rec["customer_name"], rec["service"]) == ("919000000009", "Meena", "Fan")
    assert post_job.mark_paid(job["job_id"]) is None  # not confirmed by the customer yet
    assert post_job.handle_customer_post_job_reply("919000000009", "CONFIRM")[0]
    assert not post_job.handle_customer_post_job_reply("919000000009", "PAID")[0]
    assert post_job.mark_paid(job["job_id"])["paid"] and post_job.mark_paid(job["job_id"]) is None
    assert post_job.handle_customer_post_job_reply("919000000009", "4 Nice work")[0]
    stats = post_job.get_profile_stats()
    assert stats["verified_count"] == 2 and stats["avg_rating"] == 4 and stats["review_count"] == 1
    assert stats["recent_reviews"][0]["review"] == "Nice work"
    assert storage.status()["connected"]

    assert storage.claim("calendar", job["job_id"], "flag") and not storage.claim("calendar", job["job_id"], "flag")
    storage.release("calendar", job["job_id"], "flag")
    assert storage.claim("calendar", job["job_id"], "flag")
    _check_bookings(worker)
    _check_leave(worker)
    _check_language_choice()
    _check_no_double_booking(worker)


def _check_no_double_booking(worker):
    """Two servers during a redeploy, so calendar_tool.lock does not help. On whichever storage is in use."""
    day = _future_day(worker, 40).isoformat()

    def at(hour):
        return [e for e in storage.all_docs("calendar") if e["date"] == day and e["status"] == "booked"
                and e["start"][11:16] <= hour < e["end"][11:16]]

    def book(hour, hours=1):
        return calendar_tool.book(worker, PHONE, day, hour, hours, "Fan", "Adyar", "")

    with mock.patch.object(calendar_tool, "lock", contextlib.nullcontext()):
        # The other server books after this one has looked at the calendar
        real = calendar_tool.free_slots
        for theirs, ours in ((("10:00", 1), ("10:00", 1)), (("12:00", 2), ("13:00", 1))):
            answers = [real(worker, day, ours[1]) for _ in range(1)]

            def late(*args, **kwargs):
                if answers:
                    with mock.patch.object(calendar_tool, "free_slots", real):
                        assert book(*theirs)["booked"]
                    return answers.pop()
                return real(*args, **kwargs)
            with mock.patch.object(calendar_tool, "free_slots", late):
                assert book(*ours)["booked"] is False
            assert len(at(ours[0])) == 1

        # Taken by the other server, and its booking is not saved yet
        assert calendar_tool.take(worker, day, "16:00", 1, "JOB-THEIRS")[0]
        res = book("16:00")
        assert res["booked"] is False and "16:00" not in res["free_slots"] and not at("16:00")
        # That server died: free again after a short while
        with mock.patch.object(calendar_tool, "TAKING", timedelta(0)):
            assert book("16:00")["booked"]

        # A move to a time that was just taken changes nothing. Cancelled and moved times are free at once
        job = book("09:00")["job_id"]
        assert calendar_tool.take(worker, day, "11:00", 1, "JOB-THEIRS")[0]
        assert bookings.move(worker, PHONE, day, "11:00", job)["result"] == bookings.SLOT_NOT_FREE and len(at("09:00")) == 1
        assert bookings.move(worker, PHONE, day, "15:00", job)["result"] == bookings.MOVED
        again = book("09:00")
        assert again["booked"] and bookings.cancel(PHONE, again["job_id"])["result"] == bookings.CANCELLED and book("09:00")["booked"]

        # Many at the same moment
        results, start = [], threading.Barrier(8)

        def race():
            start.wait()
            results.append(book("17:00")["booked"])
        threads = [threading.Thread(target=race) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert results.count(True) == 1 and len(results) == 8 and len(at("17:00")) == 1, results
    assert not worker_day.is_leave(date.fromisoformat(day))


def test_reminders():
    _reset_data()
    tz = workers.tz()

    def at(day, hour, minute=0):
        return datetime(2027, 1, day, hour, minute, tzinfo=tz)

    def job(job_id, **extra):
        storage.add("calendar", {"id": job_id, "date": "2027-01-05", "start": at(5, 11).isoformat(),
                                 "end": at(5, 12).isoformat(), "phone": "+123456789", "service": "Fan",
                                 "address": "Adyar", "status": "booked", **extra})

    sent = []

    def send(chat_id, text):
        sent.append((chat_id, text))

    job("JOB-A")
    job("JOB-CANCELLED", status="cancelled")
    job("JOB-LATE", booked_at=at(4, 19).isoformat())  # booked the same evening: only the 1 hour reminder
    assert reminders.send_due(send, at(4, 17, 59)) == 0
    assert reminders.send_due(send, at(4, 22)) == 0
    assert reminders.send_due(send, at(4, 20)) == 1
    assert sent[0][0] == "123456789" and "naalaiku (Tuesday 5 January) 11:00 AM" in sent[0][1], sent
    assert reminders.send_due(send, at(4, 20, 1)) == 0  # never twice
    assert reminders.send_due(send, at(5, 9, 59)) == 0
    assert reminders.send_due(send, at(5, 10)) == 2
    assert "innaiku 11:00 AM" in sent[1][1] and "JOB-CANCELLED" not in str(sent)
    assert reminders.send_due(send, at(5, 11)) == 0

    # A network problem is tried again; a customer who blocked the bot is not
    def fail(error):
        def f(chat_id, text):
            raise error
        return f
    job("JOB-B")
    assert reminders.send_due(fail(TimeoutError()), at(4, 18)) == 0
    assert reminders.send_due(send, at(4, 18, 1)) == 1
    job("JOB-C")
    assert reminders.send_due(fail(urllib.error.HTTPError("", 403, "", None, None)), at(4, 18)) == 0
    assert reminders.send_due(send, at(4, 18, 1)) == 0


def _check_language_choice():
    """/start, a tap and /language, on whichever storage is in use."""
    sent, broken = [], set()

    def call(method, **params):
        if method in broken:
            raise TimeoutError()
        sent.append((method, params))

    def say(text, chat="5551", is_worker=False):
        sent.clear()
        return language_menu.handle_message(call, chat, text, is_worker, "Ravi")

    def tap(data, chat=5551, is_worker=False):
        sent.clear()
        query = {"id": "q", "data": data, "from": {"id": chat}, "message": {"message_id": 5, "chat": {"id": chat}}}
        assert language_menu.is_tap(query)
        language_menu.handle_tap(call, query, is_worker)
        return [m for m, _ in sent]

    def saved(phone="+5551"):
        return (storage.get("customers", phone) or {}).get("language")

    assert say("/start") and "Hello" in sent[0][1]["text"] and "வணக்கம்" in sent[0][1]["text"]
    buttons = [b for row in json.loads(sent[0][1]["reply_markup"])["inline_keyboard"] for b in row]
    assert [b["text"] for b in buttons] == ["English", "தமிழ்", "Tanglish", "हिन्दी"]
    assert say("/start@SaatchiBot hello") and not say("start") and not say("naalaiku venum") and not sent
    assert saved() is None

    # A new customer, then a change. Every button works, and the answer is in the new language
    for button, lang, word in zip(buttons, language.ALL, ("English", "தமிழில்", "Tanglish-la", "हिन्दी")):
        assert tap(button["callback_data"]) == ["answerCallbackQuery", "sendMessage"]
        assert saved() == lang and word in sent[1][1]["text"] and sent[1][1]["chat_id"] == "5551"
    assert say("/LANGUAGE") and "reply_markup" in sent[0][1] and "Hello" not in sent[0][1]["text"]

    # Nothing else on the record changes, and no other customer's
    storage.add("customers", {**CustomerMemory().load("+5552"), "name": "Meena", "jobs": [{"job_id": "JOB-LANG"}]})
    before = storage.get("customers", "+5552")
    tap("lang:tamil", chat=5552)
    assert storage.get("customers", "+5552") == {**before, "language": "tamil"} and saved() == "hindi"
    # Saving the chat afterwards keeps the choice
    record = CustomerMemory().load("+5552")
    CustomerMemory.add_turn(record, "user", "Please talk to me in English now")
    CustomerMemory().save(record)
    assert saved("+5552") == "tamil" and language.of_customer(CustomerMemory().load("+5552")) == "tamil"

    # Not a language, a database problem, and an old tap that Telegram does not accept any more
    assert tap("lang:french") == ["answerCallbackQuery"] and saved() == "hindi"
    with mock.patch.object(storage, "change_if", side_effect=TimeoutError()):
        assert tap("lang:english") == ["answerCallbackQuery"] and "again" in sent[0][1]["text"]
    assert saved() == "hindi"
    broken.add("answerCallbackQuery")
    assert tap("lang:english") == ["sendMessage"] and saved() == "english"
    broken.clear()

    # The worker gets no buttons and no language: his messages stay in Tanglish
    assert say("/start", "777", True) and "reply_markup" not in sent[0][1] and "Tanglish" in sent[0][1]["text"]
    assert tap("lang:hindi", 777, True) == ["answerCallbackQuery"] and storage.get("customers", "+777") is None


def test_chosen_language_in_every_message():
    """From the reminder to the rating. The customer always writes English, so only the choice can decide.
    Job IDs, prices and times are the same in every language, and the worker always reads Tanglish."""
    worker = json.loads((_real_data / "worker.json").read_text(encoding="utf-8"))
    tz = workers.tz()
    for lang in language.ALL:
        _reset_data()
        storage.add("customers", {**CustomerMemory().load("+555"), "language": lang, "jobs": [{"job_id": "JOB-A", "service": "Fan"}],
                                  "turns": [{"role": "user", "text": "Can you come and fix my fan?"}]})
        event = {"id": "JOB-A", "date": "2027-01-05", "start": "2027-01-05T11:00:00+05:30", "end": "2027-01-05T12:00:00+05:30",
                 "phone": "+555", "service": "Fan", "address": "Adyar", "status": "booked"}
        storage.add("calendar", event)
        customer, to_worker = [], []

        def check(text, *parts):
            assert language.detect(text) == lang and all(p in text for p in parts), (lang, text)

        def call(method, **p):
            (to_worker if p["chat_id"] == "777" else customer).append(p["text"])

        # Reminders
        def send(chat_id, text):
            assert chat_id == "555"
            customer.append(text)
        assert reminders.send_due(send, datetime(2027, 1, 4, 19, tzinfo=tz)) == 1
        assert reminders.send_due(send, datetime(2027, 1, 5, 10, 30, tzinfo=tz)) == 1
        check(customer[0], "11:00 AM", "JOB-A", "Adyar", "5")
        check(customer[1], "11:00 AM", "JOB-A", "Adyar")

        # Cancel, move and the list of bookings
        for kind in (bookings.CANCELLED, bookings.MOVED, bookings.TOO_LATE):
            check(bookings.text(kind, lang, "Ravi", event, "2027-01-04T09:00:00+05:30"), "JOB-A", "11:00 AM")
        assert "9:00 AM" in bookings.text(bookings.MOVED, lang, "Ravi", event, "2027-01-04T09:00:00+05:30")
        assert "JOB-A" in bookings.text(bookings.ALREADY_CANCELLED, lang, "Ravi", event)
        future = {**event, "id": "JOB-B", "start": "2099-01-05T11:00:00+05:30"}
        check(bookings.checked_reply("Your booking is cancelled", "+556", lang))
        storage.add("calendar", future)
        check(bookings.checked_reply("Your booking is cancelled", "+555", lang), "JOB-B", "11:00 AM")

        # The worker's YES and NO, with the quote
        quote = ToolRunner(worker, CustomerMemory().load("+555"), lang).run(
            "get_quote", {"items": [{"service_key": "fan_install", "quantity": 15}]})
        assert quote["labour_total"] == 5250
        for kind in ("job", "emergency"):
            for answer in (approvals.YES, approvals.NO):
                text = approvals.customer_text({"kind": kind, "summary": "15 fans", "quote": quote}, answer, "Ravi", lang)
                check(text, "Ravi", *(["₹5250"] if (kind, answer) == ("job", "yes") else []))

        # Done, CONFIRM, PAID and the rating
        customer.clear()
        with mock.patch.object(telegram_bot, "call", call), mock.patch.object(telegram_bot, "WORKER_CHAT_ID", "777"):
            for upi_id in ("", "ravi@okaxis"):
                storage.delete("work_records", "JOB-A")
                with mock.patch.object(config, "UPI_ID", upi_id):
                    assert telegram_bot.handle_command("777", "777", "/done JOB-A 700 ok", "Ravi")
                    check(customer[-1], "JOB-A", "₹700", "CONFIRM")
                    handled, text, pdf = post_job.handle_customer_post_job_reply("555", "CONFIRM")
                check(text, "JOB-A", "700", "PAID", *([upi_id] if upi_id else []))
            assert telegram_bot.handle_command("555", "555", "/summary", "Ravi")
            check(customer[-1], "Ravi")
            assert telegram_bot.handle_command("555", "555", "PAID", "Ravi")
            check(customer[-1], "JOB-A", "₹700")
            assert telegram_bot.handle_command("777", "777", "PAID JOB-A", "Ravi")
            check(customer[-1], "JOB-A", "₹700", "Ravi")
            handled, text, _ = post_job.handle_customer_post_job_reply("555", "5 Super work")
            assert handled and storage.get("work_records", "JOB-A")["rating"] == 5
            check(text, "5/5", "Ravi Kumar")

            # Errors: also when the database cannot say which language was chosen
            for kind in (telegram_bot.PROBLEM, telegram_bot.VOICE):
                check(telegram_bot.error_text(kind, 555))
                assert language.detect(telegram_bot.error_text(kind, 777)) == "tanglish"
            with mock.patch.object(storage, "get", side_effect=TimeoutError()):
                assert "small problem" in telegram_bot.error_text(telegram_bot.PROBLEM, 555)

            # The worker hears about a booking from the calendar, not in the customer's language
            telegram_bot.notify_worker("फ़ैन लगवाना है", ["JOB-B"])
        alert = to_worker[-1].split("\n\n", 2)[2]
        assert all(w in alert for w in ("Velai: Fan", "Neram: Monday 5 January, 11:00 AM", "Adyar", "JOB-B")), alert
        assert not any(language.detect(t.split("\n\n", 2)[-1]) in ("tamil", "hindi") for t in to_worker), to_worker

    assert all(set(t) == set(language.ALL) for t in (
        approvals._CUSTOMER_TEXT, bookings._TEXTS, worker_jobs._TEXTS, reminders._TEXTS, worker_only._TEXTS, post_job._TEXTS,
        worker_reply.FROM_WORKER, telegram_bot._TEXTS, agent_module._NOT_FINISHED, agent_module._ASKED, language_menu._SAVED, context._LANGUAGE_NAMES))


def test_ai_language():
    """What the AI model is told, and the texts around its replies."""
    _reset_data()
    worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
    with mock.patch.object(config, "GEMINI_API_KEY", "test"), mock.patch.object(agent_module.genai, "Client"):
        agent = agent_module.SaatchiAgent()

    def turn(message, answer):
        """Returns (reply, system rules the model got)."""
        agent.client.models.generate_content = mock.Mock(return_value=mock.Mock(function_calls=[], text=answer))
        reply = agent.handle_message(PHONE, message)
        return reply, agent.client.models.generate_content.call_args.kwargs["config"].system_instruction

    # Not chosen: the language of the new message
    for message, lang in (("Please come tomorrow morning", "english"), ("मुझे दो पंखे लगवाने हैं", "hindi"), ("ok", "hindi"),
                          ("Mujhe do fan lagwana hai", "hindi"), ("நாளைக்கு வாங்க", "tamil"), ("naalaiku vaanga", "tanglish")):
        reply, rules = turn(message, "")
        assert reply == agent_module._NOT_FINISHED[lang][agent_module.NOT_PASSED], (message, reply)
        assert "new message is written in" in rules and "chose this language" not in rules

    # Chosen: that one, whatever the customer writes
    storage.change_if("customers", PHONE, {}, {"language": "hindi"})
    reply, rules = turn("Please come tomorrow morning", "")
    assert language.detect(reply) == "hindi" and "chose this language: Hindi, in Devanagari" in rules
    assert "new message is written in" not in rules and "/language" in rules
    assert turn("Hello there my friend", "नमस्ते!")[0] == "नमस्ते!" and CustomerMemory().load(PHONE)["language"] == "hindi"

    # A Hindi reply that claims a change that did not happen is replaced too
    for claim in ("आपकी बुकिंग रद्द कर दी गई है।", "बुकिंग कैंसिल हो गई", "मैंने रद्द कर दिया है", "Booking cancel kar di hai",
                  "Aapki booking cancel ho gayi", "आपकी बुकिंग का समय बदल दिया गया है", "बुकिंग रीशेड्यूल कर दी है"):
        assert "कोई बुकिंग नहीं बदली" in turn("cancel", claim)[0], claim
    for text in ("2 घंटे पहले तक रद्द कर सकते हैं।", "बुकिंग रद्द नहीं हुई है।", "कौन सी बुकिंग रद्द करनी है?", "क्या मैं रद्द कर दूँ?"):
        assert turn("cancel", text)[0] == text
    for lang in language.ALL:  # the bot's own texts are true, and must not look like a false claim
        assert bookings.checked_reply(bookings._TEXTS[lang]["none"], PHONE, lang) == bookings._TEXTS[lang]["none"]

    # Dates for the model are already in the customer's language, and the real date does not change
    day = _future_day(worker)
    for lang in language.ALL:
        free = ToolRunner(worker, CustomerMemory().load(PHONE), lang).run("get_free_slots", {"date": day.isoformat()})
        assert free["date"] == day.isoformat() and [language.clock24(s) for s in free["slots"]] == calendar_tool.free_slots(
            worker, day.isoformat())["slots"]
        assert free.get("day_for_customer") == (language.day_text(day, lang) if lang in ("tamil", "hindi") else None)
        runner = ToolRunner(worker, {**CustomerMemory().load(f"+91900000000{language.ALL.index(lang)}"), "turns": [PRICE_SHOWN]}, lang)
        booked = runner.run("book_job", {"date": day.isoformat(), "start_time": free["slots"][0], "service": "Fan", "address": "12 Main Road, Adyar",
                                         "items": ONE_FAN})
        assert language.day_text(day, lang) in runner.replies[0] and booked["date"] == day.isoformat()
    assert language.day_text(date(2027, 1, 5), "hindi") == "5 जनवरी (मंगलवार)"
    assert language.day_text(date(2027, 1, 5), "tamil") == "5 ஜனவரி (செவ்வாய்)"


def test_unanswered_message_goes_to_the_worker():
    """No answer from the AI, or the Gemini limit: the customer hears "passed" only when the worker has the message."""
    _reset_data()
    worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
    with mock.patch.object(config, "GEMINI_API_KEY", "test"), mock.patch.object(agent_module.genai, "Client"):
        agent = agent_module.SaatchiAgent(telegram_bot.pass_to_worker)
    limit = agent_module.genai.errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})
    sent, answer = [], [{"ok": True}]

    def call(method, **p):
        if isinstance(answer[0], Exception):
            raise answer[0]
        sent.append((p["chat_id"], p["text"]))
        return answer[0]

    def turn(message, *steps, token="x", chat="777"):
        sent.clear()
        agent.client.models.generate_content = mock.Mock(side_effect=steps)
        with mock.patch.multiple(telegram_bot, call=call, TOKEN=token, WORKER_CHAT_ID=chat):
            return agent.handle_message(PHONE, message, "Meena R (@meena)")

    def tool(name, args):
        function = mock.Mock(args=args)
        function.name = name
        content = agent_module.types.Content(role="model", parts=[agent_module.types.Part(text="x")])
        return mock.Mock(function_calls=[function], text="", candidates=[mock.Mock(content=content)])

    empty = mock.Mock(function_calls=[], text="")
    quote = tool("get_quote", {"items": [{"service_key": "fan_install", "quantity": 1}]})
    message = "Please fix my kitchen light today"
    for steps in ([limit], [TimeoutError()], [empty], [quote, limit], [quote] * agent_module.MAX_TOOL_ROUNDS):
        for lang in language.ALL:
            storage.add("customers", {**CustomerMemory().load(PHONE), "language": lang, "name": None, "turns": []})
            texts = {k: t.format(worker=worker["name"]) for k, t in agent_module._NOT_FINISHED[lang].items()}
            assert all(language.detect(t) == lang for t in texts.values()), texts
            answer[0] = {"ok": True}
            assert turn(message, *steps) == texts["passed"]
            assert len(sent) == 1 and sent[0][0] == "777" and message in sent[0][1] and "Meena R (@meena)" in sent[0][1]
            assert [t["text"] for t in CustomerMemory().load(PHONE)["turns"]] == [message, texts["passed"]]
            # Not sent: never say that it was
            for answer[0] in (TimeoutError(), urllib.error.HTTPError("", 403, "", None, None), {"ok": False}):
                assert turn(message, *steps) == texts["not_passed"]
            answer[0] = {"ok": True}
            assert turn(message, *steps, chat="") == turn(message, *steps, token="") == texts["not_passed"] and not sent

    # The saved name comes first. A very long message still fits. Saving the chat may fail after the worker was told
    storage.change_if("customers", PHONE, {}, {"name": "Meena", "language": "english"})
    assert "passed your message" in turn("x" * 5000, limit) and len(sent[0][1]) < 4096
    assert "Customer: Meena\nContact: Meena R (@meena)" in sent[0][1]
    with mock.patch.object(agent.memory, "save", side_effect=TimeoutError()):
        assert "passed your message" in turn(message, limit)

    # A normal answer sends nothing
    assert turn(message, mock.Mock(function_calls=[], text="Sure!")) == "Sure!" and not sent

    # Booked, then the limit: the customer hears about the booking
    day = _future_day(worker)
    for hour, lang in enumerate(language.ALL, 10):
        _reset_data()  # a first booking: a returning customer is asked about the address instead
        storage.add("customers", {**CustomerMemory().load(PHONE), "language": lang, "turns": [PRICE_SHOWN]})
        reply = turn(message, tool("book_job", {"date": day.isoformat(), "start_time": f"{hour}:00", "service": "Light",
                                                "address": "12 Main Road, Adyar", "items": [{"service_key": "light_install", "quantity": 1}]}), limit)
        event = storage.get("calendar", agent.new_jobs[0])
        assert event["id"] in reply and bookings.when(event["start"], lang) in reply and not sent, reply
        assert language.detect(reply) == lang

    assert telegram_bot.sender_of({}) == "" and telegram_bot.sender_of({"first_name": "Meena"}) == "Meena"
    assert telegram_bot.sender_of({"first_name": "Meena", "last_name": "R", "username": "meena"}) == "Meena R (@meena)"


def test_voice_note_goes_to_the_worker_when_it_cannot_be_read():
    """Through the bot loop: the Gemini limit is reached while the voice note is turned into text."""
    _reset_data()
    storage.add("customers", {**CustomerMemory().load("+555"), "name": "Meena", "language": "english"})

    def run(user, broken=""):
        sent, polls = [], []

        def call(method, **p):
            if method == "getUpdates":
                polls.append(1)
                if len(polls) > 1:
                    raise KeyboardInterrupt
                return {"result": [{"update_id": 1, "message": {"message_id": 9, "chat": {"id": user}, "voice": {"file_id": "f"},
                                                                "from": {"id": user, "first_name": "Meena"}}}]}
            if (method, p.get("chat_id")) == (broken, "777"):
                raise TimeoutError()
            sent.append((method, str(p["chat_id"]), p.get("text") or p))
            return {"ok": True}
        fake = mock.MagicMock()
        fake.return_value.worker = {"name": "Ravi"}
        with mock.patch.multiple(telegram_bot, call=call, TOKEN="x", WORKER_CHAT_ID="777", SaatchiAgent=fake,
                                 genai=mock.MagicMock(), transcribe_voice=mock.Mock(side_effect=RuntimeError("429"))), \
                mock.patch.object(reminders, "run_forever"):
            try:
                telegram_bot.main()
            except KeyboardInterrupt:
                pass
        return sent

    sent = run(555)
    assert [(m, c) for m, c, _ in sent] == [("forwardMessage", "777"), ("sendMessage", "777"), ("sendMessage", "555")], sent
    assert sent[0][2]["from_chat_id"] == 555 and sent[0][2]["message_id"] == 9
    assert "Customer: Meena" in sent[1][2] and "passed your message to Ravi" in sent[2][2]
    for broken in ("forwardMessage", "sendMessage"):
        text = run(555, broken)[-1][2]
        assert "send it again" in text and "passed" not in text, text
    sent = run(777)  # the worker's own voice note is not sent to him again
    assert len(sent) == 1 and "thirumba anuppureengala" in sent[0][2], sent


def test_returning_customer_confirms_the_address():
    """A second booking waits for the address, whatever the AI model does, and older bookings keep their own."""
    worker = json.loads((_real_data / "worker.json").read_text(encoding="utf-8"))
    day = _future_day(worker).isoformat()
    old, new = "A-11, Premier Mills", "5 Gandhi Street, Adyar"
    with mock.patch.object(config, "GEMINI_API_KEY", "test"), mock.patch.object(agent_module.genai, "Client"):
        agent = agent_module.SaatchiAgent()

    def turn(message, *steps):
        """A step is the model's text, or the arguments of its book_job call."""
        answers = []
        for step in steps:
            function = mock.Mock(args=step)
            function.name = "book_job"
            content = agent_module.types.Content(role="model", parts=[agent_module.types.Part(text="x")])
            answers.append(mock.Mock(function_calls=[] if isinstance(step, str) else [function], candidates=[mock.Mock(content=content)],
                                     text=step if isinstance(step, str) else ""))
        agent.client.models.generate_content = mock.Mock(side_effect=answers)
        reply = agent.handle_message(PHONE, message)
        assert agent.client.models.generate_content.call_count == len(steps), message
        return reply

    work = {"09": ("fan_install", "Fan"), "10": ("light_install", "Light"), "11": ("mcb_replace", "MCB"), "12": ("switch_replace", "Switch"),
            "13": ("inverter_install", "Inverter"), "14": ("new_point_wiring", "Wiring")}

    def job(at, address=old, kind=""):
        """Different work every hour, so only the address is asked."""
        key, service = work[kind or at[:2]]
        return {"date": day, "start_time": at, "service": service, "address": address, "items": [{"service_key": key, "quantity": 1}]}

    def booked():
        return [(e["start"][11:16], e["address"]) for e in storage.all_docs("calendar")]

    def start(lang="english"):
        """A customer with one booking at the old address."""
        _reset_data()
        storage.add("customers", {**CustomerMemory().load(PHONE), "language": lang, "turns": [PRICE_SHOWN]})
        assert turn("Book a fan at A-11, Premier Mills", job("09:00")).count("JOB-") == 1  # the first one: not asked
        assert booked() == [("09:00", old)] and not agent.buttons

    def tap(n, buttons=None):
        data = json.loads(buttons or agent.buttons)["inline_keyboard"][0][n]["callback_data"]
        assert len(data) <= 64
        return agent.booking_tap(PHONE, address_check, *address_check.parse_tap({"data": data}))

    # Every language: asked with two buttons, nothing booked. Same address: booked at once, and only once
    for lang in language.ALL:
        start(lang)
        reply = turn("10 AM please", job("10:00", "Premier Mills"))  # shortened by the model
        assert old in reply and language.detect(reply) == lang and len(booked()) == 1 and agent.new_jobs == [], reply
        buttons = agent.buttons
        assert len(json.loads(buttons)["inline_keyboard"][0]) == 2
        answered, reply = tap(0)
        assert answered and booked()[1:] == [("10:00", old)] and agent.new_jobs[0] in reply and old in reply
        assert language.detect(reply) == lang
        assert tap(0, buttons)[0] is False and len(booked()) == 2

        # Different address: asked for it, a question in between books nothing, then booked there
        turn("And 11 AM", job("11:00"))
        answered, reply = tap(1)
        assert answered and language.detect(reply) == lang and len(booked()) == 2
        assert turn("How long will it take?", "One hour.") == "One hour." and len(booked()) == 2
        assert "NOT BOOKED YET: MCB" in context._memory_block(CustomerMemory().load(PHONE))
        assert turn("5 Gandhi Street, Adyar", job("11:00", new)).count("JOB-") == 1
        assert booked() == [("09:00", old), ("10:00", old), ("11:00", new)]
        # Each one keeps its own address, also in the memory and on the invoice
        record = CustomerMemory().load(PHONE)
        bookings.sync_jobs(record)
        assert [j["address"] for j in record["jobs"]] == [old, old, new] and "NOT BOOKED" not in context._memory_block(record)
        assert [post_job.create_work_record(j["job_id"], 1)[0]["address"] for j in record["jobs"]] == [old, old, new]
        # The next booking is asked again, now with the newest address
        assert new in turn("And 12", job("12:00", new)) and len(booked()) == 3

    # The model tries again without an answer: asked again. Also after "different" with the same old address
    start()
    turn("10 AM", job("10:00"))
    assert old in turn("Hurry up", job("10:00", "A11 Premier Mills")) and len(booked()) == 1
    tap(1)
    assert old in turn("hmm", job("10:00")) and len(booked()) == 1
    # A new address typed instead of a tap
    assert turn("No, at 5 Gandhi Street, Adyar", job("10:00", new)).count("JOB-") == 1 and booked()[-1] == ("10:00", new)

    # Typed answers, without the AI model. "yes" counts only right after the question
    for same, other in (("Same address.", "different"), ("yes", "No"), ("aama", "vera address"), ("அதே முகவரி", "வேறு முகவரி"),
                        ("वही पता", "दूसरा पता")):
        start()
        turn("10 AM", job("10:00"))
        turn(other)
        assert len(booked()) == 1
        turn("same as before I think", job("10:00"))
        turn(same)
        assert booked()[1:] == [("10:00", old)], same
    turn("11 AM", job("11:00"))
    turn("Is Ravi good?", "Yes!")
    assert turn("yes", "OK") == "OK" and len(booked()) == 2

    # The time was taken while the customer was thinking: not booked. The address stays confirmed for another time
    start()
    turn("10 AM", job("10:00"))
    calendar_tool.book(worker, "+1234567890", day, "10:00", 1, "x", "y", "")
    answered, reply = tap(0)
    assert answered and "nothing is booked" in reply and agent.new_jobs == [] and len(booked()) == 2
    assert turn("12 then", job("12:00", kind="10")).count("JOB-") == 1 and booked()[-1] == ("12:00", old)
    # A time that is not free is not asked about, and an answer is not valid for ever
    assert turn("10 AM", job("10:00"), "Not free") == "Not free" and not agent.buttons
    turn("1 PM", job("13:00"))
    record = CustomerMemory().load(PHONE)
    record["address_check"]["at"] = "2020-01-01T10:00:00+05:30"
    storage.update("customers", record)
    assert tap(0, address_check.buttons(record["address_check"], "english"))[0] is False

    # A question that could not be saved is not sent
    with mock.patch.object(agent.memory, "save", side_effect=TimeoutError()):
        try:
            turn("1 PM", job("13:00"))
            raise AssertionError("the error must reach telegram_bot.py")
        except TimeoutError:
            pass

    # Telegram: the worker hears about the booking after the tap, not before. A database problem books nothing
    turn("2 PM", job("14:00"))
    sent = []
    data = json.loads(agent.buttons)["inline_keyboard"][0][0]["callback_data"]
    query = {"id": "q", "data": data, "message": {"chat": {"id": int(PHONE[1:])}}}
    with mock.patch.object(telegram_bot, "WORKER_CHAT_ID", "777"), mock.patch.object(
            telegram_bot, "call", lambda method, **p: sent.append((method, str(p.get("chat_id")), p["text"]))):
        count = len(booked())
        with mock.patch.object(storage, "get", side_effect=TimeoutError()):
            telegram_bot.handle_booking_tap(agent, query)
        assert [m for m, _, _ in sent] == ["answerCallbackQuery"] and len(booked()) == count
        sent.clear()
        telegram_bot.handle_booking_tap(agent, query)
        assert [(m, c) for m, c, _ in sent[1:]] == [("sendMessage", PHONE[1:]), ("sendMessage", "777")], sent
        assert old in sent[2][2] and "2:00 PM" in sent[2][2] and len(booked()) == count + 1
        sent.clear()
        telegram_bot.handle_booking_tap(agent, query)
        assert [m for m, _, _ in sent] == ["answerCallbackQuery"] and len(booked()) == count + 1


def test_same_work_price_and_times():
    """Already booked for the same work: add or move. Quantity and price before every booking. 9:00 AM in every language."""
    worker = json.loads((_real_data / "worker.json").read_text(encoding="utf-8"))
    day = _future_day(worker).isoformat()
    with mock.patch.object(config, "GEMINI_API_KEY", "test"), mock.patch.object(agent_module.genai, "Client"):
        agent = agent_module.SaatchiAgent()

    def turn(message, *steps):
        """A step is the model's text, or (tool, arguments). Returns (reply, results the model got)."""
        answers, results = [], []
        for step in steps:
            function = mock.Mock(args=None if isinstance(step, str) else step[1])
            function.name = step[0]
            content = agent_module.types.Content(role="model", parts=[agent_module.types.Part(text="x")])
            answers.append(mock.Mock(function_calls=[] if isinstance(step, str) else [function], candidates=[mock.Mock(content=content)],
                                     text=step if isinstance(step, str) else ""))
        agent.client.models.generate_content = mock.Mock(side_effect=answers)
        run = agent_module.ToolRunner.run

        def spy(self, name, args):
            results.append(run(self, name, args))
            return results[-1]
        with mock.patch.object(agent_module.ToolRunner, "run", spy):
            return agent.handle_message(PHONE, message), results

    def book(at, quantity=2, key="fan_install", service="Fan installation", **more):
        return "book_job", {"date": day, "start_time": at, "service": service, "address": "12 Main Road, Adyar",
                            "items": [{"service_key": key, "quantity": quantity}], **more}

    def booked():
        return [e["start"][11:16] for e in storage.all_docs("calendar") if e["status"] == "booked"]

    def tap(n, check=same_service):
        data = json.loads(agent.buttons)["inline_keyboard"]
        data = [b for row in data for b in row][n]["callback_data"]
        assert len(data.encode()) <= 64
        return agent.booking_tap(PHONE, check, *check.parse_tap({"data": data}))

    for lang in language.ALL:
        _reset_data()
        storage.add("customers", {**CustomerMemory().load(PHONE), "language": lang})
        # Without a quantity nothing is booked, and it is never taken as 1
        for items in (None, [], [{"service_key": "fan_install"}], [{"service_key": "fan_install", "quantity": 0}],
                      [{"service_key": "fan_install", "quantity": "some"}]):
            _, results = turn("Fan", ("book_job", {**book("10:00 AM")[1], "items": items}), "How many?")
            assert "quantity" in results[0]["reason"] and booked() == [], items
        # The price first, also when the model tries twice in the same turn
        _, results = turn("2 fans at 10", book("10:00 AM"), book("10:00 AM"), "OK, book it?")
        assert [r["booked"] for r in results] == [False, False] and results[1]["labour_total"] == 700 and booked() == []
        turn("Hmm", "2 fans, Rs. 1,700 or JOB-700")  # another number
        assert turn("yes", book("10:00 AM"), "?")[1][0]["booked"] is False
        turn("Hmm", "2 x 350 = Rs. 700. Book it?")
        reply, _ = turn("yes", book("10:00 AM"))
        job = agent.new_jobs[0]
        event = storage.get("calendar", job)
        assert booked() == ["10:00"] and event["labour_total"] == 700 and event["items"][0]["qty"] == 2
        assert all(w in reply for w in (job, "10:00 AM", "Rs. 700", "Ceiling fan installation\n", ": 2\n", "Adyar")), reply
        assert language.detect(reply) == lang

        # The same work again: shown, two buttons, nothing changed
        reply, _ = turn("1 fan at 3 PM", book("3:00 PM", 1))
        assert all(w in reply for w in (job, "10:00 AM", "3:00 PM")) and language.detect(reply) == lang, reply
        assert booked() == ["10:00"] and agent.new_jobs == [] and agent.buttons.count("callback_data") == 2
        assert "add_another" in context._memory_block(CustomerMemory().load(PHONE))
        # Add another: then the address question with the new price, then booked
        add = agent.buttons
        answered, reply = tap(0)
        assert answered and "Rs. 350" in reply and "Adyar" in reply and booked() == ["10:00"] and agent.buttons
        assert language.detect(reply) == lang
        answered, reply = tap(0, address_check)
        assert answered and "Rs. 350" in reply and "3:00 PM" in reply and booked() == ["10:00", "15:00"]
        agent.buttons = add
        assert tap(0)[0] is False and len(booked()) == 2  # an old button

        # Now there are two: one move button for each
        turn("Fan at 4 PM", book("16:00", 1))
        assert agent.buttons.count("callback_data") == 3
        answered, reply = tap(2)
        assert answered and "4:00 PM" in reply and booked() == ["10:00", "16:00"] and agent.new_jobs == [], reply
        assert language.detect(reply) == lang

    # Typed answers, without the AI model. "yes" is not clear, so it is asked again
    for answer, times in (("Add another.", ["10:00"]), ("move it", ["15:00"]), ("maathunga", ["15:00"]), ("एक और", ["10:00"])):
        _reset_data()
        calendar_tool.book(worker, PHONE, day, "10:00", 1, "Ceiling fans x2", "Adyar", "")  # from before items were kept
        reply, _ = turn("Fan at 3 PM", book("3:00 PM", 1))
        assert "Ceiling fans x2" in reply
        assert "Ceiling fans x2" in turn("yes", book("3:00 PM", 1))[0] and booked() == ["10:00"]
        assert agent.handle_message(PHONE, answer) and booked() == times, answer
    # In their own words: the model says so, but only after the question
    _reset_data()
    calendar_tool.book(worker, PHONE, day, "10:00", 1, "Fan", "Adyar", "")
    reply, _ = turn("One more fan at 3 PM", book("3:00 PM", 1, add_another=True))
    assert "JOB-" in reply and agent.buttons.count("svc:") == 2
    turn("I want this one as well please", book("3:00 PM", 1, add_another=True))
    assert agent.buttons.count("addr:") == 2 and booked() == ["10:00"]

    # Other work, a past booking and another customer's are not asked about
    for key, service in (("light_install", "Tube light fitting"), ("mcb_replace", "MCB")):
        assert not same_service.find(PHONE, service, [{"service_key": key}], worker["rate_card"]), service
    assert not same_service.find("+1234567890", "Fan", [{"service_key": "fan_install"}], worker["rate_card"])
    # The same time again is the same booking, not a second one
    _, results = turn("Fan at 10", book("10:00 AM", 1), "You have it already")
    assert "already has JOB-" in results[0]["reason"] and "10:00 AM" not in results[0]["free_slots"]

    # The new time, or the old booking, is gone when they answer
    for check in ("slot", "booking"):
        _reset_data()
        old = calendar_tool.book(worker, PHONE, day, "10:00", 1, "Fan", "Adyar", "")["job_id"]
        storage.add("customers", {**CustomerMemory().load(PHONE), "language": "english"})
        turn("Fan at 3 PM", book("3:00 PM", 1))
        if check == "slot":
            calendar_tool.book(worker, "+1234567890", day, "15:00", 1, "x", "y", "")
            assert "changed nothing" in tap(1)[1] and storage.get("calendar", old)["start"][11:16] == "10:00"
        else:
            bookings.cancel(PHONE, old)
            assert "already cancelled" in tap(1)[1] and booked() == []

    # Work that is not on the rate card is never given a price
    quote = ToolRunner(worker, CustomerMemory().load(PHONE))._booking_quote([{"service_key": "fan_install", "quantity": 2},
                                                                           {"service_key": "other", "quantity": 1}])
    assert quote["labour_total"] is None
    for lang in language.ALL:
        text = bookings.price_text(quote, lang)
        assert "2 x Ceiling fan installation" in text and "700" not in text and "Rs" not in text

    # Times: in the slot list, in the rules, and in what the model writes
    _reset_data()
    for lang in language.ALL:
        free = ToolRunner(worker, CustomerMemory().load(PHONE), lang).run("get_free_slots", {"date": day})
        assert free["slots"][0] == "9:00 AM" and "3:00 PM" in free["slots"] and "15:00" not in free["slots"]
    for text, expected in (("09:00, 10:00 or 15:30", "9:00 AM, 10:00 AM or 3:30 PM"), ("காலை 09:00 மணி", "காலை 9:00 AM மணி"),
                           ("दोपहर 12:00 बजे", "दोपहर 12:00 PM बजे"), ("9:00 AM to 10:00 p.m.", "9:00 AM to 10:00 p.m."),
                           ("3:00 or 02:00", "3:00 or 02:00"), ("JOB-1 2027-01-08 at 14:00.", "JOB-1 2027-01-08 at 2:00 PM.")):
        assert turn("When?", text)[0] == expected, text
    rules = agent.client.models.generate_content.call_args.kwargs["config"].system_instruction
    assert "9:00 AM to 6:00 PM" in rules
    for text, expected in (("9:00 AM", "09:00"), ("9 am", "09:00"), ("3:00 p.m.", "15:00"), ("12:00 PM", "12:00"), ("15:00", "15:00"), ("x", "x")):
        assert language.clock24(text) == expected


def test_all_bookings_are_listed_and_cancelled():
    """The live bug: two bookings, one moved with the button and one less than 2 hours away. Only the second was answered."""
    worker = json.loads((_real_data / "worker.json").read_text(encoding="utf-8"))
    tz = workers.tz()
    day = _future_day(worker, 2).isoformat()
    with mock.patch.object(config, "GEMINI_API_KEY", "test"), mock.patch.object(agent_module.genai, "Client"):
        agent = agent_module.SaatchiAgent()

    def turn(message, *steps):
        """A step is the model's text or a list of (tool, arguments). No steps: the model must not be asked."""
        answers = []
        for step in steps:
            functions = [] if isinstance(step, str) else [mock.Mock(args=args) for _, args in step]
            for function, (name, _) in zip(functions, [] if isinstance(step, str) else step):
                function.name = name
            content = agent_module.types.Content(role="model", parts=[agent_module.types.Part(text="x")])
            answers.append(mock.Mock(function_calls=functions, candidates=[mock.Mock(content=content)],
                                     text=step if isinstance(step, str) else ""))
        agent.client.models.generate_content = mock.Mock(side_effect=answers)
        reply = agent.handle_message(PHONE, message)
        assert agent.client.models.generate_content.call_count == len(steps), message
        return reply

    def start(lang="english"):
        """JOB-SOON in 90 minutes, and a job moved from 9 to 11 AM with the button. Returns its ID."""
        _reset_data()
        soon = datetime.now(tz) + timedelta(minutes=90)
        storage.add("calendar", {"id": "JOB-SOON", "date": soon.date().isoformat(), "start": soon.isoformat(), "phone": PHONE,
                                 "end": (soon + timedelta(hours=1)).isoformat(), "service": "Fan", "address": "Adyar", "status": "booked"})
        moved = calendar_tool.book(worker, PHONE, day, "09:00", 1, "Fan", "Adyar", "")["job_id"]
        calendar_tool.book(worker, "+1234567890", day, "15:00", 1, "Fan", "Secret", "")
        # The misleading old reply is in the chat
        storage.add("customers", {**CustomerMemory().load(PHONE), "language": lang, "turns": [
            {"role": "assistant", "text": "You have one booking: JOB-SOON", "at": datetime.now(tz).isoformat()}]})
        turn("Fan at 11", [("book_job", {"date": day, "start_time": "11:00 AM", "service": "Fan", "address": "12 Main Road, Adyar", "items": ONE_FAN})])
        data = next(b for row in json.loads(agent.buttons)["inline_keyboard"] for b in row if moved in b["callback_data"])
        assert agent.booking_tap(PHONE, same_service, *same_service.parse_tap({"data": data["callback_data"]}))[0]
        assert storage.get("calendar", moved)["start"][11:16] == "11:00"
        return moved

    def status(job):
        return storage.get("calendar", job)["status"]

    for lang in language.ALL:
        # Listed by code: a clear message without the model, another one with its tool
        job = start(lang)
        for steps in ([], [[("list_bookings", {})]]):
            reply = turn("What are my bookings?" if not steps else "Remind me what I have with Ravi", *steps)
            assert job in reply and "JOB-SOON" in reply and "11:00 AM" in reply and reply.count("JOB-") == 2, reply
            assert language.detect(reply) == lang

        # Cancel all: a result for each one, and the worker is asked about the late one only
        for steps in ([], [[("cancel_all_bookings", {})]]):
            job = start(lang)
            reply = turn("Cancel all my bookings" if not steps else "I do not need Ravi any more, drop everything", *steps)
            lines = {j: next(x for x in reply.split("\n") if j in x) for j in (job, "JOB-SOON")}
            assert lines[job].startswith("✅") and lines["JOB-SOON"].startswith("⚠️") and "Ravi Kumar" in lines["JOB-SOON"], reply
            assert language.detect(reply) == lang and reply.count("JOB-") == 2
            assert status(job) == "cancelled" and status("JOB-SOON") == "booked"
            assert [t["summary"].count("JOB-SOON") for t in storage.all_docs("worker_inbox")] == [1]
            assert "BOOKING CANCELLED" in storage.get("calendar", job)["worker_notice"]
            assert all(e["status"] == "booked" for e in storage.all_docs("calendar") if e["phone"] != PHONE)
            reply = turn("What are my bookings?")
            assert job not in reply and "JOB-SOON" in reply

    # The cause: the model cancels one at a time. Its second call was never made
    job = start()
    reply = turn("Cancel both of these for me", [("cancel_booking", {"job_id": "JOB-SOON"})], [("cancel_booking", {"job_id": job})], "Done!")
    assert "JOB-SOON" in reply and "less than 2 hours" in reply and job in reply and "is cancelled" in reply and "Done!" not in reply
    assert status(job) == "cancelled"
    # It repeats itself, or forgets the ID: nothing else is cancelled. The Gemini limit after the first: still told
    job = start()
    reply = turn("Cancel the first one", [("cancel_booking", {"job_id": "JOB-SOON"})], [("cancel_booking", {"job_id": "JOB-SOON"})],
                 [("cancel_booking", {"job_id": ""})], "Done!")
    assert reply.count("JOB-SOON") == 1 and status(job) == "booked"
    agent.client.models.generate_content = mock.Mock(side_effect=[mock.Mock(
        function_calls=[c], candidates=[mock.Mock(content=agent_module.types.Content(role="model", parts=[agent_module.types.Part(text="x")]))])
        for c in [mock.Mock(args={"job_id": job})] if not setattr(c, "name", "cancel_booking")] + [TimeoutError()])
    assert "is cancelled" in agent.handle_message(PHONE, "Cancel the other one") and status(job) == "cancelled"

    # One fails: the other one is still cancelled, and the customer hears both
    job = start()
    second = calendar_tool.book(worker, PHONE, day, "16:00", 1, "Light", "Adyar", "")["job_id"]
    real = bookings.cancel

    def broken(phone, job_id, *args):
        if job_id == job:
            raise TimeoutError()
        return real(phone, job_id, *args)
    with mock.patch.object(bookings, "cancel", broken):
        reply = turn("cancel all")
    assert "❌ " + job in reply and "✅ " + second in reply and "JOB-SOON" in reply
    assert status(job) == "booked" and status(second) == "cancelled"

    # The worker could not be asked about the late one: the customer is not told that he was
    job = start()
    with mock.patch.object(storage, "add", side_effect=TimeoutError()):
        reply = turn("Cancel all my bookings")
    assert "❌ JOB-SOON" in reply and "passing" not in reply and "✅ " + job in reply and status(job) == "cancelled"

    # Nothing booked
    _reset_data()
    assert "no upcoming" in turn("Show my bookings") and "no upcoming" in turn("Cancel all my bookings")

    # Only clear messages are taken by code
    for text in ("What are my bookings?", "show my bookings", "my bookings", "When is my booking?", "Do I have any bookings?",
                 "en bookings enna?", "ennoda booking eppo", "என் புக்கிங் என்ன?", "मेरी बुकिंग क्या है?", "मेरी बुकिंग दिखाओ"):
        assert booking_requests.parse(text) == booking_requests.LIST, text
    for text in ("Cancel all my bookings", "please cancel everything.", "ella booking cancel pannunga", "cancel both",
                 "எல்லா புக்கிங்கை ரத்து செய்யுங்கள்", "मेरी सभी बुकिंग रद्द कर दो"):
        assert booking_requests.parse(text) == booking_requests.CANCEL_ALL, text
    for text in ("Do not cancel all my bookings", "Cancel all except Saturday", "Can I cancel all my bookings?", "cancel my booking",
                 "ella booking cancel panna vendam", "Cancel all my bookings and book Monday", "I want a booking", "book my fan",
                 "What is the price?", "all", "", "cancel", "सभी बुकिंग रद्द मत करो", "எல்லா புக்கிங் ரத்து வேண்டாம்"):
        assert booking_requests.parse(text) is None, text


def test_channels():
    """A message goes back where the customer writes from, and the ID of another channel never reaches Telegram."""
    for raw, expected, channel in (("+555123456", "+555123456", "telegram"), ("9876543210", "+919876543210", "telegram"),
                                   ("whatsapp:+91 98765 43210", "whatsapp:+919876543210", "whatsapp"), ("web:ab12", "web:ab12", "web")):
        found = channels.customer_id(raw)
        assert found == expected == channels.from_address(channels.address(found)) and channels.of(found) == channel

    _reset_data()
    telegram, web = [], []
    tz = workers.tz()

    def call(method, **p):
        telegram.append((str(p.get("chat_id")), p.get("text")))

    def setup(customer):
        telegram.clear(), web.clear()
        storage.add("customers", {**CustomerMemory().load(customer), "language": "english", "jobs": [{"job_id": "JOB-W", "service": "Fan"}]})
        storage.add("calendar", {"id": "JOB-W", "date": "2027-01-05", "start": "2027-01-05T11:00:00+05:30", "phone": customer,
                                 "end": "2027-01-05T12:00:00+05:30", "service": "Fan", "address": "Adyar", "status": "booked"})

    def remind():
        return reminders.send_due(lambda c, t: call("x", chat_id=c, text=t), datetime(2027, 1, 4, 19, tzinfo=tz))

    with mock.patch.dict(channels.senders, {"web": lambda c, t: web.append((c, t))}), \
            mock.patch.multiple(telegram_bot, call=call, WORKER_CHAT_ID="777"):
        setup("web:ab12")
        assert remind() == 1
        # The worker's YES
        record = CustomerMemory().load("web:ab12")
        ToolRunner({"rate_card": {}}, record).run("escalate_to_worker", {"kind": "job", "reason": "r", "summary": "Rewiring"})
        CustomerMemory().save(record)
        ticket = storage.all_docs("worker_inbox")[-1]["id"]
        approvals.handle_tap(call, {"id": "q", "data": f"yes:{ticket}", "from": {"id": 777}, "message": {"chat": {"id": 777}}}, "777", "Ravi")
        # Done, CONFIRM, PAID
        assert telegram_bot.handle_command("777", "777", "/done JOB-W 700 ok", "Ravi")
        handled, text, _ = post_job.handle_customer_post_job_reply("web:ab12", "CONFIRM")
        assert handled and language.detect(text) == "english"
        assert telegram_bot.handle_command("777", "777", "PAID JOB-W", "Ravi")
        assert [c for c, _ in web] == ["web:ab12"] * 4, web
        for (_, text), word in zip(web, ("tomorrow", "said OK", "CONFIRM", "rating")):
            assert word in text, text
        assert telegram and all(c in ("777", "None") for c, _ in telegram), telegram

        # No sender for WhatsApp yet: nothing goes to Telegram, and it is not tried every minute
        setup("whatsapp:+919876543210")
        assert remind() == 0 and not telegram and storage.get("calendar", "JOB-W")[reminders.DAY_BEFORE]


def test_many_customers_at_the_same_time():
    """Buttons and new jobs belong to one reply, and two changes of one customer never undo each other."""
    _reset_data()
    worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
    day = _future_day(worker).isoformat()
    with mock.patch.object(config, "GEMINI_API_KEY", "test"), mock.patch.object(agent_module.genai, "Client"):
        agent = agent_module.SaatchiAgent()
    both = threading.Barrier(2, timeout=10)
    function = mock.Mock(args={"date": day, "start_time": "10:00 AM", "service": "Fan", "address": "12 Main Road, Adyar", "items": ONE_FAN})
    function.name = "book_job"
    content = agent_module.types.Content(role="model", parts=[agent_module.types.Part(text="x")])

    def model(contents, **_):
        both.wait()  # both customers are in the middle of their turn
        text = contents[-1].parts[0].text
        return mock.Mock(function_calls=[function] if text == "book" else [], text="Hello", candidates=[mock.Mock(content=content)])
    agent.client.models.generate_content = model
    storage.add("customers", {**CustomerMemory().load("web:a"), "turns": [PRICE_SHOWN], "contact": {"phone": "+919876543210"}})
    seen = {}

    def ask(customer, message):
        reply = agent.handle_message(customer, message)
        both.wait()
        seen[customer] = (reply, list(agent.new_jobs), agent.buttons)

    def run(*jobs):
        threads = [threading.Thread(target=f, args=a) for f, *a in jobs]
        [t.start() for t in threads]
        [t.join(20) for t in threads]
    run((ask, "web:a", "book"), (ask, "web:b", "hi"))
    assert len(seen["web:a"][1]) == 1 and seen["web:a"][1][0] in seen["web:a"][0]
    assert seen["web:b"] == ("Hello", [], "")

    # The worker answers while the same customer's turn is running
    record = CustomerMemory().load("web:b")
    ToolRunner(worker, record).run("escalate_to_worker", {"kind": "job", "reason": "r", "summary": "Rewiring"})
    CustomerMemory().save(record)
    ticket = {**storage.all_docs("worker_inbox")[-1], "status": "approved", "answered_at": "2027-01-01T10:00:00+05:30"}
    running, answered = threading.Event(), []

    def slow(**_):
        running.set()
        threading.Event().wait(0.3)
        answered.append("model")
        return mock.Mock(function_calls=[], text="Slow answer")
    agent.client.models.generate_content = slow

    def answer():
        running.wait(5)
        approvals._save_on_customer(ticket, "Ravi said OK")
        answered.append("worker")
    run((agent.handle_message, "web:b", "hello"), (answer,))
    record = CustomerMemory().load("web:b")
    assert answered == ["model", "worker"]
    assert [t["text"] for t in record["turns"]][-3:] == ["hello", "Slow answer", "Ravi said OK"]
    assert record["open_tickets"][0]["status"] == "approved"


def test_test_jobs_are_not_on_the_profile():
    _reset_data()
    for job_id, rating, review in (("JOB-T1", 5, "Super work"), ("JOB-REAL", 4, "Neat")):
        storage.add("work_records", {"job_id": job_id, "customer_chat_id": "555", "verified_at": "2026-12-31 10:00", "rating": rating, "review": review})
    sent = []

    def say(text, user="777"):
        with mock.patch.object(telegram_bot, "WORKER_CHAT_ID", "777"), mock.patch.object(
                telegram_bot, "call", lambda method, **p: sent.append((p["chat_id"], p["text"]))):
            assert telegram_bot.handle_command(user, user, text, "Ravi")
        assert sent[-1][0] == user
        return sent[-1][1]
    before, count = post_job.get_profile_stats(), len(storage.all_docs("work_records"))
    assert "only" in say("/testjob JOB-T1", "555").lower() or "mattum" in sent[-1][1]
    assert "illa" in say("/testjob JOB-NONE") and "Format" in say("/testjob") and "Format" in say("/testjob JOB-T1 what")
    assert post_job.get_profile_stats() == before and before["avg_rating"] == 4.5
    assert "delete aagala" in say("/testjob job-t1")
    stats = post_job.get_profile_stats()
    assert stats["avg_rating"] == 4 and stats["verified_count"] == 2 and [r["job_id"] for r in stats["recent_reviews"]] == ["JOB-REAL"]
    say("/testjob JOB-REAL"), say("/testjob JOB-OLD001")
    stats = post_job.get_profile_stats()
    assert stats["verified_count"] == stats["review_count"] == 0 and stats["avg_rating"] is None  # the page says "No ratings yet"
    assert len(storage.all_docs("work_records")) == count and storage.get("work_records", "JOB-T1")["review"] == "Super work"
    for job_id in ("JOB-T1", "JOB-REAL", "JOB-OLD001"):
        assert "real job" in say(f"/testjob {job_id} undo")
    assert post_job.get_profile_stats() == before


class _Site:
    """The website with a made-up AI model, a worker chat that only records, and as many browsers as needed."""

    def __init__(self):
        from fastapi import FastAPI
        _reset_data()
        with mock.patch.object(config, "GEMINI_API_KEY", "test"), mock.patch.object(agent_module.genai, "Client"):
            self.agent = agent_module.SaatchiAgent()
        self.model = self.agent.client.models.generate_content = mock.Mock(
            side_effect=lambda **_: mock.Mock(function_calls=[], text="Hello there"))
        self.app, self.sent, self.works = FastAPI(), [], True
        web.add_to(self.app, self.agent)
        home.add_to(self.app, self.agent.worker)
        worker_page.add_to(self.app)
        find_page.add_to(self.app, self.agent.worker)
        find_page._kept = None
        join_page.add_to(self.app, self.agent.worker, web._own_page)
        self.day = _future_day(self.agent.worker, 7).isoformat()

    def call(self, method, **p):
        if not self.works:
            raise OSError("down")
        self.sent.append((str(p.get("chat_id")), p.get("text", "")))
        return {"ok": True}

    def __enter__(self):
        self.patch = mock.patch.multiple(telegram_bot, call=self.call, WORKER_CHAT_ID="777", TOKEN="x")
        self.budget = mock.patch.object(limits, "model", limits.ModelBudget(sleep=lambda s: None))
        self.wait = mock.patch.object(limits, "WAIT", 0)
        [p.start() for p in (self.patch, self.budget, self.wait)]
        return self

    def __exit__(self, *_):
        [p.stop() for p in (self.patch, self.budget, self.wait)]

    def browser(self):
        from fastapi.testclient import TestClient
        return _Browser(TestClient(self.app, base_url="https://saatchi.test", headers={"Origin": "https://saatchi.test"}))

    def to_worker(self, word):
        return [t for c, t in self.sent if c == "777" and word in t]


class _Browser:
    def __init__(self, http):
        self.http, self.n = http, 0

    def post(self, path, status=200, **body):
        self.n += 1
        res = self.http.post(f"/chat/{path}", json={"cid": f"test-{id(self)}-{self.n}", "lang": "english", "agreed": True, **body})
        assert res.status_code == status, (path, res.status_code, res.text)
        return res.json()

    def say(self, text, **more):
        return self.post("message", text=text, **more)["messages"][-1]["text"]

    def state(self):
        return self.http.get("/chat/state").json()

    def book(self, day, time, status=200, service="fan_install", quantity=2, total=700, **more):
        where = {} if "address" in more or "place" in more else {"place": {"door": "12", "street": "Gandhi Street", "area": "Adyar"}}
        return self.post("book", status, service=service, quantity=quantity, date=day, time=time, total=total, **where, **more)

    def tap(self, label):
        data = [b["data"] for m in self.state()["messages"] for b in m["buttons"] if b["text"] == label][-1]
        return self.post("tap", data=data)["messages"][-1]["text"]

    def contact(self, name="Meena", phone="98765 43210"):
        self.post("contact", name=name, phone=phone)
        return self.tap("Yes, correct")

    @property
    def id(self):
        return web._id_of(self.http.cookies[web.COOKIE])


def test_website_booking():
    """Price, time, address, number: booked without the AI model, and every visitor sees only their own chat."""
    with _Site() as site:
        a, b = site.browser(), site.browser()
        page = a.http.get("/chat")
        assert "Ravi Kumar" in page.text and "Velachery" in page.text and "{{" not in page.text
        policy = page.headers["content-security-policy"]
        assert "default-src 'none'" in policy and "script-src 'self'" in policy and "unsafe" not in policy
        for file in re.findall(r'(?:src|href)="(/static/[^"]+)"', page.text) + [f"/static/{f}" for f in site_pages.FILES]:
            assert a.http.get(file).status_code == 200
        for file in ("web.py", "../web.py", "..%2fweb.py", "%2e%2e/%2e%2e/.env", "chat.html", "fonts/OFL.txt"):
            assert a.http.get(f"/static/{file}").status_code == 404, file
        assert a.state()["messages"] == [] and not storage.all_docs("web_chats")  # looking creates nothing

        slots = a.http.get("/chat/slots", params={"service": "fan_install", "quantity": 2, "date": site.day}).json()
        assert slots["slots"][0] == {"time": "09:00", "label": "9:00 AM"} and slots["slots"][-1]["time"] == "16:00"  # 2 fans, 2 hours
        reply = a.book(site.day, "10:00")
        assert reply["form"] == "contact" and "Rs. 700" in reply["messages"][-1]["text"] and not storage.all_docs("calendar")
        cookie = a.http.cookies.jar
        cookie = next(c for c in cookie if c.name == web.COOKIE)
        assert cookie.secure and cookie.has_nonstandard_attr("HttpOnly") and len(cookie.value) == 43
        assert cookie.value not in json.dumps([storage.all_docs("web_chats"), storage.all_docs("customers")])

        for bad in ("12345", "98765432100", "5876543210", "+1 9876543210", "abcdefghij", ""):
            a.post("contact", 422, name="Meena", phone=bad)
        a.post("contact", 422, name=" 99 ", phone="9876543210")
        reply = a.post("contact", name="Meena\nJob ID: X", phone="+91 98765-43210")
        assert "+91 98765 43210" in reply["messages"][-1]["text"] and not storage.all_docs("calendar")
        a.tap("No, change it")
        assert a.state()["form"] == "contact" and not storage.get("customers", a.id).get("contact")
        reply = a.contact()
        job = storage.all_docs("calendar")
        assert len(job) == 1 and job[0]["id"] in reply and "Rs. 700" in reply and job[0]["phone"] == a.id
        alert = site.to_worker("NEW JOB")
        assert len(alert) == 1 and "+91 98765 43210 (website, not verified)" in alert[0] and "Meena" in alert[0]
        assert "98765 43210" not in json.dumps(storage.get("customers", a.id)["turns"])  # the AI model never reads it
        assert site.model.call_count == 0

        # Another browser with the same number: an own, empty chat
        assert b.state()["messages"] == [] and b.say("show my bookings").count("JOB-") == 0
        b.contact()
        assert b.id != a.id and job[0]["id"] not in json.dumps(b.state()) and job[0]["id"] in a.say("show my bookings")
        b.book(site.day, "10:00")  # taken
        assert len(storage.all_docs("calendar")) == 1 and "not free" in b.state()["messages"][-1]["text"]
        taken = calendar_tool.book(site.agent.worker, PHONE, site.day, "11:00", 1, "Fan", "Adyar", "")  # from Telegram
        assert taken["booked"] is False

        # A button of somebody else, a made-up cookie, another website
        a.book(site.day, "14:00")
        data = a.state()["messages"][-1]["buttons"][0]["data"]
        assert data.startswith("svc:add") and b.post("tap", data=data)["messages"] and len(storage.all_docs("calendar")) == 1
        fake = site.browser()
        fake.http.cookies.set(web.COOKIE, "A" * 43)
        assert fake.state()["messages"] == [] and fake.say("hi") and len(list(fake.http.cookies.jar)) == 2  # it got a new one
        body = {"cid": "12345678", "text": "hi", "agreed": True}
        for headers in ({"Origin": "https://evil.test"}, {"Origin": ""}, {"Content-Type": "text/plain"}):
            assert a.http.post("/chat/message", content=json.dumps(body), headers=headers).status_code == 403
        assert a.http.post("/chat/message", json={**body, "text": "x" * 30000}).status_code == 413

        # The other questions: another booking or move it, then the address
        assert "booking is confirmed" in a.tap("Add another")  # the address was chosen on the page
        assert len(storage.all_docs("calendar")) == 2
        # Moved and cancelled for real
        assert "cancel" in a.say("cancel all my bookings").lower()
        assert all(e["status"] == "cancelled" for e in storage.all_docs("calendar")) and len(site.to_worker("CANCEL")) >= 1


def test_worker_page():
    """Only facts from the project, in every language, and it opens even when the database does not answer."""
    assert {tuple(t) for t in worker_page.TEXTS.values()} == {tuple(worker_page.TEXTS[language.ENGLISH])}
    with _Site() as site:
        http, worker = site.browser().http, site.agent.worker
        pages = {lang: http.get("/ravi", params={"lang": lang}) for lang in language.ALL}
        for lang, page in pages.items():
            t, text = worker_page.TEXTS[lang], page.text
            assert page.status_code == 200 and "{" not in text and "unsafe" not in page.headers["content-security-policy"], lang
            for item in worker["rate_card"].values():
                assert f"Rs. {item['price']}<" in text and site_pages.word(item["label"], lang) in text
                assert "u_" + item["unit"] in t
            assert all("w_" + w in t for w in worker["needs_site_visit"])
            assert all(site_pages.word(a, lang) in text for a in site_pages.areas(worker))
            assert t["no_ratings"] in text and text.count(f'href="/chat?lang={lang}"') == 4 and html.escape(t["example"]) in text
            for file in re.findall(r'(?:src|href)="(/(?:static|chat)[^"]*)"', text):
                assert http.get(file).status_code == 200, file
            assert text.count('class="up"') == 6 and text.count('class="down"') == 1
        assert pages[language.TAMIL].text.startswith('<!DOCTYPE html>') and '<html lang="ta">' in pages[language.TAMIL].text
        assert http.get("/ravi", headers={"Accept-Language": "hi-IN"}).text == pages[language.HINDI].text

        rated = {"verified_at": "2026-12-30 10:00", "customer_chat_id": "1", "service": "Fan repair"}
        storage.add("work_records", {**rated, "job_id": "JOB-T", "rating": 1, "review": "only a test", "customer_name": "Tester", "test": True})
        assert worker_page.TEXTS[language.ENGLISH]["no_ratings"] in http.get("/ravi?lang=english").text
        storage.add("work_records", {**rated, "job_id": "JOB-R", "rating": 5, "review": "<script>x</script>", "customer_name": "Priya Sundaram"})
        text = http.get("/ravi?lang=english").text
        assert "from 1 rating<" in text and "&lt;script&gt;x" in text and "<script>x" not in text
        assert "Priya, 5/5" in text and "Sundaram" not in text and "only a test" not in text and "No ratings yet" not in text

        for old, new in (("/profile", "/ravi"), ("/profile?lang=tamil", "/ravi?lang=tamil"), ("/profile?lang=//evil.example", "/ravi")):
            reply = http.get(old, follow_redirects=False)
            assert reply.status_code == 307 and reply.headers["location"] == new
        from fastapi.testclient import TestClient
        with mock.patch.object(config, "GEMINI_API_KEY", "test"), mock.patch.object(agent_module.genai, "Client"):
            from app import main
        real = TestClient(main.app)  # not started, so no Telegram
        assert "Rs. 350" in real.get("/ravi").text and "JOB-SAMPLE" in real.get("/").text and real.get("/health/db").status_code == 200
        assert real.get("/health").json() == {"status": "ok", "worker": worker["business"]}
        assert real.get("/profile/qr.png").headers["content-type"] == "image/png"
        with mock.patch.object(post_job, "get_profile_stats", side_effect=PyMongoError("down")):
            page = http.get("/ravi?lang=english")
            assert page.status_code == 200 and "Rs. 350" in page.text and worker_page.TEXTS[language.ENGLISH]["down"] in page.text
            assert "No ratings yet" not in page.text  # not known, so not claimed


def test_saatchi_home_page():
    """Saatchi's own page: every message on it is what the product really sends, and nothing is promised that does not exist."""
    assert home.STORY == make_story.make(), "Messages changed: run  python make_story.py"
    assert {tuple(t) for t in home.TEXTS.values()} == {tuple(home.TEXTS[language.ENGLISH])}
    with _Site() as site:
        http, worker = site.browser().http, site.agent.worker
        for lang in language.ALL:
            with mock.patch.object(storage, "all_docs", side_effect=PyMongoError("down")):  # opens without the database
                page = http.get("/", params={"lang": lang})
            t, text = home.TEXTS[lang], page.text
            assert page.status_code == 200 and "{" not in text and "unsafe" not in page.headers["content-security-policy"], lang
            title = text.partition("<title>")[2].partition("</title>")[0]
            assert "Saatchi" in title and worker["business"] not in text  # the brand is Saatchi, not the sample worker
            assert f'href="/chat?lang={lang}"' in text and 'href="https://t.me/niru_saatchi_bot"' in text and f'href="/ravi?lang={lang}"' in text
            row = text.partition('<li class="next">')[2].partition("</li>")[0]
            assert "WhatsApp" in row and t["next"] in row and t["now"] not in row and text.count("WhatsApp") == 1
            for message in ("ask", "booked", "alert", "evening", "hour", "done", "rate", "summary", "leave", "moved", "cancelled"):
                assert html.escape(home.STORY[lang][message]) in text, (lang, message)
            files = re.findall(r'(?:src|href)="(/(?:static|ravi|chat)[^"]*)"', text)
            assert sum(".webp" in f for f in files) == 3 and all(http.get(f).status_code == 200 for f in files)
            assert text.count(f'href="/join?lang={lang}"') == 3 and html.escape(t["need_p"]) in text
            assert "<form" not in text and "<input" not in text
            chat = http.get("/chat", params={"lang": lang}).text
            assert site_pages.texts(worker, lang)["demo_for"] in chat and worker["business"] in chat and "Saatchi" in chat.partition("</header>")[0]
        assert http.get("/", headers={"Accept-Language": "ta"}).text == http.get("/?lang=tamil").text
        assert http.get("/static/story.json").status_code == 404


def test_find_a_worker():
    """/find: active workers who agreed, by trade, with their own ratings only. The sample is marked, and nobody's number is shown."""
    assert {tuple(t) for t in find_page.TEXTS.values()} == {tuple(find_page.TEXTS[language.ENGLISH])}
    site = _Site()
    storage.outside = None
    try:
        with site:
            http = site.browser().http

            def page(lang="english"):
                find_page._kept = None
                res = http.get("/find", params={"lang": lang})
                assert res.status_code == 200 and "{" not in res.text and "unsafe" not in res.headers["content-security-policy"]
                return res.text
            for lang in language.ALL:
                text = page(lang)
                assert find_page.TEXTS[lang]["empty"] in text and text.count('class="card"') == 1 and find_page.TEXTS[lang]["sample_p"] in text
                assert f'href="/find?lang={lang}"' in http.get("/", params={"lang": lang}).text
            storage.add("workers", {**KUMAR, "listed": True})
            storage.add("workers", {**KUMAR, "id": "raja", "listed": True, "business": "Raja <b>Paints", "trade": "Painter", "area": "Anywhere in Madurai"})
            storage.add("workers", {**KUMAR, "id": "off", "listed": True, "active": False, "business": "Stopped"})
            storage.add("workers", {**KUMAR, "id": "older", "business": "Never Asked"})  # joined before the page existed
            with workers.acting_for("kumar"):
                for n, (stars, test) in enumerate(((4, False), (5, False), (1, True))):
                    storage.add("work_records", {"job_id": f"JOB-{n}", "customer_chat_id": "1", "customer_name": "Secret Person", "verified_at": "2026-12-30 10:00",
                                                 "rating": stars, "review": "Nice", "test": test})
            text = page()
            plumbers, painters = text.partition("<h2>Plumber</h2>")[2].partition("<h2>Painter</h2>")[::2]
            assert "Kumar Plumbing" in plumbers and '4.5</strong> out of 5, 2 ratings' in plumbers and "2 verified jobs" in plumbers and "Rs.\u00a0250" in plumbers
            assert "Raja &lt;b&gt;Paints" in painters and "New, no ratings yet" in painters.partition("Sample: ")[0] and "Anywhere in Madurai" in painters
            assert "<h2>Carpenter" not in text and not re.search("Stopped|Never Asked|Secret|888|kumar@bank", text)
            assert 'href="/kumar?lang=english"' in text and text.index("Raja") < text.index("Ravi")
            storage.change_if("workers", "raja", {}, {"active": False})
            assert "Raja" in http.get("/find").text and "Raja" not in page()  # the list is kept for a minute
            find_page._kept = None
            with mock.patch.object(storage, "all_docs", side_effect=PyMongoError("down")):
                assert find_page.TEXTS["english"]["down"] in http.get("/find").text
    finally:
        storage.outside = workers.RAVI


def test_work_without_a_price():
    """Nobody makes a price up: the worker is asked, and after YES the work can be booked. Two trades, and names that Saatchi itself needs."""
    site, doc = _Site(), {"id": "888", "lang": "english", "name": "Kumar Works", "trade": ["Electrician", "Plumber"], "area": "Salem", "listed": True,
                          "days": signup.WEEK, "hours": ["08:00", "20:00"], "services": [{"label": "Tap repair", "price": None}, {"label": "Fan installation", "price": 300}]}
    storage.add("workers", {"id": "kumar", "active": True, "chat_id": "888", **signup._profile(doc)})
    storage.outside = None
    try:
        with mock.patch.object(config, "GEMINI_API_KEY", "test"), mock.patch.object(agent_module.genai, "Client"):
            from app.main import app as whole
        first = {part for route in whole.routes for part in [getattr(route, "path", "").strip("/").split("/")[0]] if part and "{" not in part}
        assert first - workers.RESERVED <= {"ravi", "qr.png", "openapi.json"}, first  # a new page of Saatchi must be added there
        for name in ("Join Works", "Find It", "Chat"):
            assert signup._new_id(name)[:-1] in workers.RESERVED
        assert site_pages.page_url({"id": "join"}) == "/w/join" and site_pages.page_url({"id": "kumar"}) == "/kumar"
        with site:
            a = site.browser()
            for lang in language.ALL:
                for path in ("/kumar", "/find"):
                    page = a.http.get(path, params={"lang": lang}).text
                    assert site_pages.TEXTS[lang]["no_price"] in page and "None" not in page and "Rs.\u00a0300" in page.replace("Rs. ", "Rs.\u00a0"), (path, lang)
            text = a.http.get("/find").text
            assert text.count("Kumar Works</a>") == 2 and "Electrician, Plumber" in a.http.get("/kumar").text

            def book(time, total=0, status=200):
                a.n += 1
                res = a.http.post("/kumar/chat/book", json={"cid": f"no-price-{a.n}", "lang": "english", "agreed": True, "service": "tap_repair", "quantity": 2, "date": site.day,
                                  "time": time, "total": total, "place": {"door": "1", "street": "Main Road", "area": "Salem"}})
                assert res.status_code == status, res.text
                return status == 200 and res.json()["messages"][-1]["text"]
            book("10:00", 500, 409)
            assert "name and mobile number" in book("10:00") and not site.sent  # the worker must know whom to call
            def post(path, **body):
                a.n += 1
                return a.http.post(f"/kumar/chat/{path}", json={"cid": f"no-price-{a.n}", "lang": "english", "agreed": True, **body}).json()["messages"]
            buttons = post("contact", name="Meena", phone="98765 43210")[-1]["buttons"]
            assert "no fixed price for this work" in post("tap", data=buttons[0]["data"])[-1]["text"] and "has not answered" in book("10:00")
            asked = [t for c, t in site.sent if c == "888"]
            assert len(asked) == 1 and "Tap repair x2: no price set" in asked[0] and "None" not in asked[0] and "/prices" in asked[0], asked
            assert all(w in asked[0] for w in ("Meena", "98765 43210", "10:00 AM", "1, Main Road, Salem")), asked

            def answer(yes="yes"):
                """The worker's tap on the newest request. Returns what the customer sees."""
                with workers.acting_for("kumar"):
                    newest = storage.all_docs("worker_inbox")[-1]["id"]
                query = {"id": "1", "from": {"id": 888}, "message": {"message_id": 1, "chat": {"id": 888}}, "data": f"kumar~{yes}:{newest}"}
                telegram_bot.handle_tap(site.agent, query)
                return a.http.get("/kumar/chat/state").json()["messages"][-1]

            def booked():
                with workers.acting_for("kumar"):
                    return [e["start"][11:16] for e in storage.all_docs("calendar")]
            # Another time: the old request is useless, and YES books the new one at once
            assert "no fixed price" in book("11:00")
            with workers.acting_for("kumar"):
                assert [bool(t.get("replaced")) for t in storage.all_docs("worker_inbox")] == [True, False]
            slip = answer()
            assert booked() == ["11:00"] and slip["kind"] == "slip" and "booking is confirmed" in slip["text"] and len(slip["buttons"]) == 2
            n = len(a.http.get("/kumar/chat/state").json()["messages"])
            answer()
            assert booked() == ["11:00"] and len(a.http.get("/kumar/chat/state").json()["messages"]) == n  # a second tap does nothing
            # One YES is for one booking. NO books nothing
            assert "no fixed price" in book("14:00") and "cannot take this job" in answer("no")["text"] and booked() == ["11:00"]
            # The time was taken before the YES: the customer hears that, and can take another one without a new question
            book("15:00")
            with workers.acting_for("kumar"):
                calendar_tool.book(workers.current(), "+1", site.day, "15:00", 1, "Other", "Salem", "")
            assert "3:00 PM is not free any more" in answer()["text"] and booked() == ["11:00", "15:00"]
            assert "already have" in book("16:00") or "add" in book("16:00")
            book("15:00")
            with workers.acting_for("kumar"):
                storage.delete("calendar", storage.all_docs("calendar")[0]["id"])
                storage.delete("calendar", storage.all_docs("calendar")[0]["id"])
            with workers.acting_for("kumar"):
                assert not storage.all_docs("calendar")
                ticket = storage.all_docs("worker_inbox")[-1]
                said = approvals.customer_text(ticket, "yes", "Kumar Works", "english")
                assert "The labour price is confirmed on site" in said and "None" not in said
                record = storage.get("customers", ticket["customer_phone"])
                system, _ = context.ContextAssembler(workers.current(), knowledge.for_worker(workers.current())).build(record, "tap price")
                assert "tap_repair (Tap repair, no price set)" in system and "never name or guess a price" in system and "Rs None" not in system
                quote = ToolRunner(workers.current(), record).run("get_quote", {"items": [{"service_key": "tap_repair", "quantity": 1}, {"service_key": "fan_installation", "quantity": 1}]})
                assert quote["labour_total"] is None and quote["needs_worker_approval"] and "Never name a price" in quote["note"]
            assert "labour price is confirmed on site" in book("13:00").lower()
            with workers.acting_for("kumar"):
                assert storage.all_docs("calendar")[-1]["labour_total"] is None
    finally:
        storage.outside = workers.RAVI


def test_letters():
    for word, latin in (("குமார்", "Kumar"), ("முருகன்", "Murugan"), ("தங்கம்", "Thangam"), ("வெற்றி", "Vetri"), ("பச்சை", "Pachai"), ("राजकुमार", "Rajkumar"),
                        ("कमल", "Kamal"), ("Kumar வேளச்சேரி 2", "Kumar Velachery 2"), ("లక్ష్మి", "లక్ష్మి")):
        assert letters.latin(word) == latin, (word, letters.latin(word))


def test_joining_on_the_website():
    """The form on /join: nobody hears of it before its link is opened in Telegram and the summary is confirmed there."""
    assert {tuple(t) for t in join_page.TEXTS.values()} == {tuple(join_page.TEXTS[language.ENGLISH])}
    site = _Site()
    storage.outside = None
    try:
        with site:
            http = site.browser().http
            for lang in language.ALL:
                page = http.get("/join", params={"lang": lang})
                assert page.status_code == 200 and "{{" not in page.text and "form-action 'none'" in page.headers["content-security-policy"], lang
                assert "start=join" in page.text and not re.search(r"Ravi|Rs\. ?\d", page.text)  # no price is suggested
            form = {"lang": "tamil", "name": " Kumar  Plumbing ", "trade": ["Plumber"], "area": "Tambaram, Chromepet", "days": ["Sun", "Mon"],
                    "hours": ["08:00", "20:00"], "services": [{"label": "tap repair", "price": 250}], "upi": ""}

            def send(status=200, **changes):
                res = http.post("/join", json={**form, **changes})
                assert res.status_code == status, res.text
                return res.json()
            for changes, wrong in (({"name": "లక్ష్మి"}, ["name"]), ({"trade": ["King"], "area": "-"}, ["trade", "area"]), ({"trade": [], "other": "?"}, ["trade"]), ({"days": ["Xyz"]}, ["days"]),
                                   ({"hours": ["10:00", "09:00"]}, ["hours"]), ({"upi": "my upi"}, ["upi"]),
                                   ({"services": [{"label": "", "price": None}]}, ["services"]), ({"services": [{"label": "Tap", "price": 0}]}, ["services"])):
                assert send(**changes) == {"wrong": wrong}, changes
            send(422, services=[{"label": "Tap", "price": 2.5}])
            assert http.post("/join", json=form, headers={"Origin": "https://other.test"}).status_code == 403
            assert not storage.all_docs("join_forms")
            code, second, late = (send(**c)["link"].partition("?start=")[2] for c in ({"trade": "Plumber"}, {"name": "Lekha Works"}, {"name": "Late"}))
            assert re.fullmatch(r"form_[A-Za-z0-9_-]{24}", code) and code[5:] not in str(storage.all_docs("join_forms"))
            assert not storage.all_docs("signups") and not site.sent
            # Name, work and area are enough
            form = {"lang": "english", "name": "Short Form", "trade": ["Painter", "Plumber"], "area": "Salem"}
            send()
            short = storage.all_docs("join_forms")[-1]
            assert short["trade"] == ["Plumber", "Painter"] and len(short["services"]) == 6 and {s["price"] for s in short["services"]} == {None}
            assert short["days"] == signup.WEEK[:6] and short["hours"] == ["09:00", "18:00"] and short["upi"] == ""
            storage.delete("join_forms", short["id"])
            # Tamil letters, and a trade that is not in the list
            send(name="செல்வம்", area="தாம்பரம், Adyar", trade=["Mason"], other="glass fitter", services=[{"label": "கதவு", "price": None}])
            own = storage.all_docs("join_forms")[-1]
            assert (own["name"], own["area"], own["trade"], own["services"][0]["label"]) == ("Selvam", "Tambaram, Adyar", ["Mason", "Glass fitter"], "Kathavu")
            send(trade=["Painter"], other="Glass fitter", services=[{"label": "Room painting", "price": 900}])
            both = storage.all_docs("join_forms")[-1]
            assert [s["label"] for s in both["services"]] == ["Room painting", "Glass fitter"]
            storage.delete("join_forms", both["id"])
            send(trade=[], other="Glass fitter")
            assert storage.all_docs("join_forms")[-1]["services"] == [{"label": "Glass fitter", "price": None}]
            storage.add("workers", {"id": "glass", "active": True, "chat_id": "5", **signup._profile(storage.all_docs("join_forms")[-1])})
            find_page._kept = None
            assert "Glass fitter" in http.get("/find").text.partition("<h2>Other work</h2>")[2].partition("Sample: ")[0]
            storage.delete("workers", "glass")
            for doc in storage.all_docs("join_forms")[-2:]:
                storage.delete("join_forms", doc["id"])
            with mock.patch.object(limits.Window, "take", return_value=False):
                send(429)

        bot, find_page._kept = _Everybody(), None
        assert "sample worker" in bot.say(777, f"/start {code}")[0][1]
        shown = bot.say(KUMAR_ID, f"/start {code}")
        assert len(shown) == 1 and all(w in shown[0][1] for w in ("Kumar Plumbing", "Sun", "8:00 AM - 8:00 PM", "Tap repair: Rs. 250", "சரிபாருங்கள்")), shown
        assert "Kumar Plumbing" in bot.say(KUMAR_ID, f"/start {code}")[0][1]  # a second tap on START
        assert bot.say(MEENA, f"/start {code}")[0][1] == signup.OLD_FORM  # one account for each form
        bot.say(KUMAR_ID, f"/start {code}")
        sent = bot.press(KUMAR_ID, signup._T["tamil"]["send"])
        assert [c for c, _ in sent] == [str(KUMAR_ID), "777"] and "PUDHU WORKER" in sent[1][1] and "Kumar Plumbing" in sent[1][1]
        yes = bot.data(777, "Serthuko")
        assert bot.say(KUMAR_ID, f"/start {second}")[0][1] == signup._T["tamil"]["waiting"]  # what the admin is looking at does not change
        assert "w_kumar" in bot.tap(yes)[0][1]
        bot.say(KUMAR_ID, f"/start {second}")  # a worker changes the details with the form: nothing is live before "save"
        assert storage.get("workers", "kumar")["name"] == "Kumar Plumbing" and [w["id"] for w, _ in find_page.listed()] == ["kumar"]
        bot.press(KUMAR_ID, signup._T["tamil"]["save"])
        assert storage.get("workers", "kumar")["name"] == "Lekha Works"
        old = storage.all_docs("join_forms")
        assert len(old) == 1
        storage.change_if("join_forms", old[0]["id"], {}, {"at": "2026-12-01T09:00:00+05:30"})
        assert bot.say(LEKHA, f"/start {late}")[0][1] == signup.OLD_FORM and not signup._get(LEKHA)
        signup.keep_form({})
        assert len(storage.all_docs("join_forms")) == 1  # the old one is gone
    finally:
        storage.outside = workers.RAVI


def test_every_country():
    """The list of countries, and how people write amounts and names there."""
    assert len(countries.ALL) > 200 and countries.zones("IN") == ["Asia/Kolkata"] and len(countries.zones("GB")) == 1
    us = countries.zones("US")
    assert us[0] == "America/New_York" and {"America/Chicago", "America/Denver", "America/Los_Angeles", "America/Phoenix"} <= set(us)
    for code, (name, currency, _) in countries.ALL.items():
        assert countries.find(name) == countries.find(code) == code and countries.zones(code) and re.fullmatch("[A-Z]{3}", currency), code
    assert [countries.find(t) for t in ("uk", " The Netherlands.", "Dubai", "U.S.A", "india", "Narnia", "in")] == ["GB", "NL", "AE", "US", "IN", None, None]
    assert [countries.money(c, 45) for c in ("IN", "GB", "AE", "US", "CA")] == ["Rs. 45", "£45", "AED 45", "$45", "CAD 45"]
    u = signup.understand
    for country, text in (("GB", "Tap repair - £45"), ("GB", "Tap repair 45.00 GBP"), ("US", "Tap repair: $45"), ("ZA", "Tap repair R45"), ("AE", "Tap repair - 45 AED"), ("MY", "Tap repair RM 45")):
        assert u("services", text, country) == [{"label": "Tap repair", "price": 45}], text
    for country, text in (("GB", "Tap repair - €45"), ("GB", "Tap repair - 45.50"), ("IN", "Tap repair - $45"), ("AE", "Tap repair £45"), ("GB", "Tap repair USD 45")):  # another currency, or pence
        assert u("services", text, country) is None, text
    assert u("name", "José Núñez", "ES") == "Jose Nunez" and u("upi", "Bank: 12-34-56", "GB") == "Bank: 12-34-56" and u("upi", "x\u200by pay", "GB") is None
    assert signup._limit({"country": "ID", "services": [{"price": 150_000}, {"price": None}]}) == 450_000 and signup._limit({"services": []}) == signup.LIMIT
    old = {"id": "old1", "name": "Old", "lang": "tamil"}  # from before the country was asked
    _reset_data()
    storage.outside = None
    try:
        storage.add("signups", old)
        assert (signup._get("old1")["country"], signup._get("old1")["zone"]) == ("IN", "Asia/Kolkata")
        storage.add("workers", {**KUMAR, "id": "before"})
        with workers.acting_for("before"):
            assert workers.in_india() and str(workers.tz()) == "Asia/Kolkata" and workers.money(5) == "Rs. 5" and not workers.english()
    finally:
        storage.outside = workers.RAVI


def test_a_worker_in_another_country():
    """Maria in London joins on the website and Joe in the US on Telegram: their own clock and currency everywhere, and nothing Indian."""
    site = _Site()
    storage.outside = None
    try:
        with site:
            http = site.browser().http
            form = {"lang": "english", "name": "María's Plumbing", "trade": ["Plumber"], "area": "London, Camden", "country": "GB", "zone": "Europe/London",
                    "services": [{"label": "Tap repair", "price": 45}], "upi": "Bank transfer: 12-34-56 01234567"}
            for changes, wrong in (({"country": ""}, ["country"]), ({"country": "XX"}, ["country"]), ({"country": "US"}, ["zone"]), ({"country": "US", "zone": "Asia/Kolkata"}, ["zone"])):
                assert http.post("/join", json={**form, **changes}).json() == {"wrong": wrong}, changes
            code = http.post("/join", json={**form, "zone": ""}).json()["link"].partition("?start=")[2]  # only one clock there
        bot = _Everybody()
        shown = bot.say(KUMAR_ID, f"/start {code}")[0][1]
        assert all(w in shown for w in ("Country: United Kingdom\n", "Maria's Plumbing", "Tap repair: £45", "Payment: Bank transfer", "above £135")) and not re.search("Rs|UPI|India", shown), shown
        assert "United Kingdom" in bot.press(KUMAR_ID, "All correct")[1][1]
        welcome = bot.press(777, "Serthuko")
        assert "You are in your worker account" in welcome[-1][1] and "Tanglish" not in str(welcome)
        maria = storage.get("workers", "maria")
        assert (maria["country"], maria["timezone"], maria["upi_id"], maria["auto_approve_limit"]) == ("GB", "Europe/London", "", 135)

        # Joe writes his country, and picks his clock
        bot.say(LEKHA, "/join")
        bot.press(LEKHA, "English")
        assert "What time is it" in bot.say(LEKHA, "usa")[0][1]
        assert "name" in bot.press(LEKHA, "Los Angeles")[0][1]
        bot.say(LEKHA, "Joe Fix")
        bot.press(LEKHA, "Plumber"); bot.press(LEKHA, "Done")
        shown = bot.say(LEKHA, "San Diego")[0][1]
        assert "United States (Los Angeles)" in shown and "Saatchi asks you first" not in shown  # he is asked about everything: no prices yet
        bot.press(LEKHA, "All correct"); bot.press(777, "Serthuko")
        assert storage.get("workers", "joe")["timezone"] == "America/Los_Angeles"

        with site:
            at = site.browser().http
            for path in ("/maria", "/maria/chat", "/joe", "/joe/chat"):
                page = at.get(path, params={"lang": "english"}).text
                assert not re.search(r"Rs\.|₹|UPI|PIN|India|[$£]0", page), (path, re.search(r".{60}(Rs\.|₹|UPI|PIN|India|[$£]0).{60}", page))
            assert "£45<" in at.get("/maria").text and "United Kingdom" in at.get("/find").text
            n = iter(range(99))

            def post(path, **body):
                res = at.post(f"/w/maria/chat/{path}", json={"cid": f"maria-{next(n)}-xxx", "lang": "english", "agreed": True, **body})
                assert res.status_code == 200, res.text
                return res.json()["messages"][-1]["text"]
            post("book", service="tap_repair", quantity=1, date=site.day, time="10:00", total=45, place={"door": "1", "street": "High Street", "area": "Camden", "pin": "NW1 8AB"})
            post("contact", name="Ann", phone="07400 123456")  # a number there, without a country code
            post("tap", data=[b["data"] for m in at.get("/w/maria/chat/state").json()["messages"] for b in m["buttons"] if b["text"] == "Yes, correct"][-1])
            alert = next(t for c, t in site.sent if c == str(KUMAR_ID) and "NEW JOB" in t)
            assert "£45" in alert and "NW1 8AB" in alert and "+44" in alert and not re.search("Rs|₹|Velai|varum", alert), alert
        with workers.acting_for("maria"):
            job, = storage.all_docs("calendar")
            there = datetime.fromisoformat(job["start"])
            assert there.hour == 10 and there.utcoffset() == datetime(there.year, there.month, there.day, tzinfo=ZoneInfo("Europe/London")).utcoffset()
            assert calendar_tool.free_slots(workers.current(), "2027-07-05")["slots"][0] == "09:00"
            got = []
            assert reminders.send_due(lambda c, t: None, there - timedelta(minutes=90)) == 0
            assert reminders.send_worker_due(lambda c, t, b: got.append(t), "1", there - timedelta(minutes=30)) == 1
            assert "Your next job" in got[0] and "10:00 AM" in got[0]
            system, _ = context.ContextAssembler(workers.current(), knowledge.for_worker(workers.current())).build(CustomerMemory().load("+44"), "tap repair price")
            assert "United Kingdom" in system and "£45" in system and not re.search(r"Rs\b|₹|Ravi|UPI", system), re.search(r".{80}(Rs\b|₹|Ravi|UPI).{40}", system)
            record, _ = post_job.create_work_record(job["id"], 45)
            with mock.patch.object(post_job.canvas.Canvas, "drawString", autospec=True) as drawn:
                post_job.generate_pdf_invoice(record)
            lines = [c.args[3] for c in drawn.call_args_list]
            assert "Total Labour Amount Due: £45" in lines and any("How to pay: Bank transfer: 12-34-56" in t for t in lines)
            assert "£45" in worker_day.payments_text() or record["status"] == "awaiting_confirmation"

        # With a job open the country cannot change: its time and price belong to the old one
        bot.say(KUMAR_ID, "/myprofile")
        assert bot.press(KUMAR_ID, "Country")[0][1] == signup._BUSY["english"]
        bot.say(LEKHA, "/myprofile")
        bot.press(LEKHA, "Country")
        bot.press(LEKHA, "Singapore")
        bot.press(LEKHA, "save")
        joe = storage.get("workers", "joe")
        assert (joe["country"], joe["timezone"]) == ("SG", "Asia/Singapore") and joe["rate_card"]["tap_repair"]["price"] is None
        with workers.acting_for("joe"):
            assert workers.money(5) == "SGD 5"  # at once, not after the minute that it is kept
    finally:
        storage.outside = workers.RAVI


def test_pages_of_other_workers():
    """/w/kumar: his prices, chat and bookings, nothing of the sample, and no way from one worker's chat to the other's."""
    site = _Site()
    storage.add("workers", KUMAR)
    storage.add("workers", {**KUMAR, "id": "waiting", "active": False})
    storage.outside = None
    try:
        with site:
            a = site.browser()
            for lang in language.ALL:
                page, chat = (a.http.get(f"/w/kumar{p}", params={"lang": lang}) for p in ("", "/chat"))
                assert page.status_code == chat.status_code == 200
                for text in (page.text, chat.text):
                    shown = re.sub(r"<script type=.application/json.*?</script>", "", text, flags=re.DOTALL)
                    assert "{{" not in text and "<!--" not in text and "Kumar Plumbing" in text, lang
                    assert not re.search(r'Ravi|"/ravi|href="/chat', text), (lang, re.search(r'Ravi|"/ravi|href="/chat', text))
                    assert site_pages.TEXTS[lang]["demo_for"][:12] not in shown and "start=w_kumar" in text
                assert "Rs. 250<" in page.text and site_pages.word("Plumber", lang) in page.text
                t = worker_page.TEXTS[lang]
                assert not any(t[k] in page.text for k in ("warranty", "pay_p", "sunday", "where_p", "example"))  # he never said these
                assert '<details class="danger" hidden>' in chat.text
            assert a.http.get("/w/kumar/qr.png").headers["content-type"] == "image/png"
            # The short address is the same page, also with a large first letter
            for path in ("", "/chat"):
                assert a.http.get(f"/kumar{path}").text == a.http.get(f"/w/kumar{path}").text == a.http.get(f"/Kumar{path}").text
            assert 'href="/kumar/chat?lang=english"' in a.http.get("/kumar").text
            for path in ("/w/waiting", "/w/nobody", "/w/kumar/webhook/whatsapp", "/w/kumar/health/db", "/w/", "/waiting", "/nobody", "/kumar/health/db", "/kumar/join"):
                assert a.http.get(path).status_code == 404, path

            at, ravis = a.http, site.browser()
            def post(path, status=200, **body):
                a.n += 1
                res = at.post(f"/w/kumar/chat/{path}", json={"cid": f"kumar-{a.n}-xx", "lang": "english", "agreed": True, **body})
                assert res.status_code == status, res.text
                return res.json()
            slot = at.get("/w/kumar/chat/slots", params={"service": "tap_fix", "date": site.day}).json()["slots"]
            assert slot[0]["time"] == "08:00" and at.get("/w/kumar/chat/slots", params={"service": "fan_install"}).status_code == 422
            post("book", service="tap_fix", quantity=1, date=site.day, time="10:00", total=250, place={"door": "1", "street": "Main Road", "area": "Tambaram"})
            post("contact", name="Meena", phone="98765 43210")
            buttons = [b for m in at.get("/w/kumar/chat/state").json()["messages"] for b in m["buttons"]]
            done = post("tap", data=next(b["data"] for b in buttons if b["text"] == "Yes, correct"))
            assert "confirmed" in done["messages"][-1]["text"]
            assert [c for c, t in site.sent if "NEW JOB" in t] == ["888"]
            # Ravi's side knows nothing of it, and the same browser has another chat there
            assert at.get("/chat/state").json()["messages"] == []
            a.book(site.day, "10:00")
            assert len({c for c in at.cookies}) == 2
            with workers.acting_for("ravi"):
                assert storage.all_docs("calendar") == []  # waits for the number
            with workers.acting_for("kumar"):
                assert [e["service"] for e in storage.all_docs("calendar")] == ["Tap repair x1"]
    finally:
        storage.outside = workers.RAVI


def test_ticket_text():
    """Work, quantity and "labour only, parts extra" once each."""
    event = {"id": "JOB-A", "service": "Fan repair (labour only) x2", "address": "12, Adyar", "start": "2027-01-05T11:00:00+05:30",
             "items": [{"service_key": "fan_repair", "item": "Fan repair (labour only)", "qty": 2}], "labour_total": 600}
    for lang, once in (("english", ("Fan repair", "Quantity: 2", "labour only", "parts extra", "Rs. 600")), ("tanglish", ("Fan repair", "Ennikkai: 2", "parts extra")),
                       ("tamil", ("Fan repair", "எண்ணிக்கை: 2", "கூலி")), ("hindi", ("Fan repair", "संख्या: 2", "मज़दूरी"))):
        text = bookings.text(bookings.BOOKED, lang, "Ravi", event)
        assert all(text.count(w) == 1 for w in once) and "x2" not in text and "2 x" not in text, text
    fan, light = ({"service_key": k, "item": i, "qty": q} for k, i, q in (("fan_install", "Ceiling fan installation", 2), ("light_install", "Light fitting", 1)))
    text = bookings.text(bookings.BOOKED, "english", "Ravi", {**event, "items": [fan, light], "labour_total": 850})
    assert "Work: Ceiling fan installation x2, Light fitting x1\n" in text and "Quantity" not in text and "Rs. 850 (labour only, parts extra)" in text
    other = {"service_key": "other", "item": "Other work", "qty": 1}
    text = bookings.text(bookings.BOOKED, "english", "Ravi", {**event, "service": "Geyser wiring x1", "items": [other], "labour_total": None})
    assert "Work: Geyser wiring\n" in text and "Quantity: 1\nThe labour price is confirmed on site." in text
    old = bookings.text(bookings.BOOKED, "english", "Ravi", {k: v for k, v in event.items() if k not in ("items", "labour_total")})
    assert "Work: Fan repair x2\n" in old and "Quantity" not in old
    assert address_check.tidy(" 12 Gandhi Street ,  Adyar , Chennai") == "12 Gandhi Street, Adyar, Chennai"


def test_ticket_buttons():
    """Change time and cancel on the website ticket: after a question, by the rules of bookings.py, only for the own booking."""
    with _Site() as site:
        a, b = site.browser(), site.browser()
        a.book(site.day, "10:00")
        a.contact()
        b.contact(name="Kumar")
        job = storage.all_docs("calendar")[0]
        slip = a.state()["messages"][-1]
        assert slip["kind"] == "slip" and [x["text"] for x in slip["buttons"]] == ["Change time", "Cancel booking"]

        def now(job_id=job["id"]):
            return storage.get("calendar", job_id)

        # Cancel asks first. "No" changes nothing and gives the buttons back
        assert "really want to cancel" in a.tap("Cancel booking") and now()["status"] == "booked"
        assert "stays as it is" in a.tap("No, keep it") and now()["status"] == "booked" and not site.to_worker("CANCEL")
        assert [x["text"] for x in a.state()["messages"][-1]["buttons"]] == ["Change time", "Cancel booking"]

        # The times: with the length of this booking (2 fans, 2 hours), without its own time. Nobody else gets them
        def times(browser, **more):
            return browser.http.get("/chat/move-slots", params={"job_id": job["id"], **more})
        slots = [s["time"] for s in times(a, date=site.day).json()["slots"]]
        assert "10:00" not in slots and "11:00" in slots and slots[-1] == "16:00"
        assert times(b).status_code == times(site.browser()).status_code == 404 and job["id"] not in times(b).text
        b.post("move", job_id=job["id"], date=site.day, time="12:00")
        site.browser().post("move", 404, job_id=job["id"], date=site.day, time="12:00")
        b.post("tap", data=f"ticket:yes:{job['id']}")
        assert now() == job and a.http.post("/chat/move", json={}, headers={"Origin": "https://evil.test"}).status_code == 403

        # Moved for real, and the worker knows. A time that is taken meanwhile changes nothing
        reply = a.post("move", job_id=job["id"], date=site.day, time="14:00")["messages"]
        assert "booking is moved" in reply[-1]["text"] and now()["start"][11:16] == "14:00" and len(site.to_worker("BOOKING MOVED")) == 1
        assert reply[-1]["buttons"] and len(a.state()["open"]) == 1  # only the newest ones are left
        calendar_tool.book(site.agent.worker, PHONE, site.day, "09:00", 1, "Fan", "Adyar", "")
        reply = a.post("move", job_id=job["id"], date=site.day, time="09:00")["messages"][-1]
        assert "changed nothing" in reply["text"] and reply["buttons"] and now()["start"][11:16] == "14:00"
        for bad in ("2027-02-30", "x"):
            a.post("move", 422, job_id=job["id"], date=bad, time="09:00")

        # Less than 2 hours before: the worker decides
        soon, moved = datetime.now(workers.tz()) + timedelta(hours=1), now()
        storage.update("calendar", {**now(), "start": soon.isoformat(), "end": (soon + timedelta(hours=2)).isoformat()})
        a.tap("Cancel booking")
        assert "less than 2 hours" in a.tap("Yes, cancel it") and now()["status"] == "booked" and site.to_worker("Cancel: " + job["id"])
        storage.update("calendar", {**now(), "start": moved["start"], "end": moved["end"]})

        # Cancelled only after "Yes". An old button afterwards tells the truth
        a.say("hello")
        a.book(site.day, "16:00", service="fan_repair", quantity=1, total=300)
        second = storage.all_docs("calendar")[-1]["id"]
        a.tap("Cancel booking")
        assert "booking is cancelled" in a.tap("Yes, cancel it") and now(second)["status"] == "cancelled" and now()["status"] == "booked"
        assert len(site.to_worker("BOOKING CANCELLED")) == 1 and times(a).status_code == 200
        assert a.http.get("/chat/move-slots", params={"job_id": second}).status_code == 404
        # The AI model sees the question, so a typed "yes" makes sense to it
        assert any("really want to cancel" in t["text"] for t in storage.get("customers", a.id)["turns"])
        assert site.model.call_count == 1
        assert all(set(t) == set(ticket.TEXTS["english"]) for t in ticket.TEXTS.values()) and set(ticket.TEXTS) == set(language.ALL)


def test_name_and_number_go_only_to_the_worker():
    """What the form on the website promises."""
    with _Site() as site:
        a = site.browser()
        a.book(site.day, "10:00")
        a.contact(name="Meenakshi")
        a.say("When do you come?")
        asked = str(site.model.call_args)
        assert "When do you come?" in asked and "Meenakshi" not in asked and "98765" not in asked and "43210" not in asked
        assert site.to_worker("Meenakshi") and all(c == "777" for c, _ in site.sent)
        storage.add("work_records", {"job_id": "JOB-W", "customer_chat_id": a.id, "customer_name": "Meenakshi", "service": "Fan",
                                     "verified_at": "2026-12-30 10:00", "rating": 5, "review": "Good work"})
        page = a.http.get("/ravi?lang=english").text
        assert "Good work" in page and "Customer, 5/5" in page and "Meenakshi" not in page
    # Telegram customers are still greeted by name
    assert "Name: Meena" in context._memory_block({**CustomerMemory().load(PHONE), "name": "Meena"})


def test_address_form():
    with _Site() as site:
        a = site.browser()
        place = {"door": "A-11", "building": "Premier Mills", "street": "Gandhi Street", "area": "Velachery", "landmark": "", "pin": ""}
        # A required field is empty, or the PIN code is wrong: said in the page's language, and nothing is saved
        for change, word in (({"door": " "}, "door or flat number"), ({"street": ","}, "street"), ({"area": ""}, "area"), ({"pin": "60004"}, "6 digits"),
                             ({"pin": "abcdef"}, "6 digits"), ({"pin": "000042"}, "6 digits")):
            res = a.http.post("/chat/book", json={"cid": "12345678", "lang": "english", "agreed": True, "service": "fan_install", "quantity": 2, "date": site.day,
                                                  "time": "10:00", "total": 700, "place": {**place, **change}})
            assert res.status_code == 422 and word in res.json()["detail"], res.text
        a.book(site.day, "10:00", 422, address="Somewhere")  # not a saved address
        assert not storage.all_docs("web_chats") and a.state()["address"] == ""

        a.book(site.day, "10:00", place={**place, "street": " Gandhi  Street , "})
        assert "A-11, Premier Mills, Gandhi Street, Velachery\n" in a.contact() + "\n"
        assert storage.all_docs("calendar")[0]["address"] == "A-11, Premier Mills, Gandhi Street, Velachery"
        assert "Address: A-11, Premier Mills, Gandhi Street, Velachery\n" in site.to_worker("NEW JOB")[0]

        # Again: the saved address is offered, only to this browser, and not asked a second time in the chat
        saved = a.state()["address"]
        assert saved == "A-11, Premier Mills, Gandhi Street, Velachery" and site.browser().state()["address"] == ""
        light = {"service": "light_install", "quantity": 1, "total": 150}
        assert "booking is confirmed" in a.book(site.day, "13:00", address=saved, **light)["messages"][-1]["text"]
        reply = a.book(site.day, "14:00", place={**place, "door": "5", "building": "", "landmark": "Near the temple", "pin": "600 042"},
                       service="mcb_replace" if "mcb_replace" in site.agent.worker["rate_card"] else "fan_repair",
                       quantity=1, total=site.agent.worker["rate_card"].get("mcb_replace", site.agent.worker["rate_card"]["fan_repair"])["price"])
        full = "5, Gandhi Street, Velachery, Near the temple, 600042"
        assert full in reply["messages"][-1]["text"] and a.state()["address"] == full
        a.book(site.day, "16:00", 422, address=saved, **light)  # an old page with the old address
        # A saved address without a door number is not offered: the form asks for it
        storage.change_if("customers", a.id, {}, {"address": "Velachery"})
        assert a.state()["address"] == ""


def test_missing_part_of_a_typed_address_is_asked_once():
    _reset_data()
    worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
    for address, parts in (("12 Gandhi Street, Adyar", []), ("A-11, Premier Mills, Gandhi Street, Velachery", []), ("Flat B, Lake Road, Guindy", []),
                           ("12/3 2nd Cross Street, Mylapore", []), ("12, Gandhi Nagar", []), ("7 Gandhi St Velacheri", []), ("१२ गांधी रोड, अड्यार", []),
                           ("Adyar", ["door"]), ("2nd Street, Adyar", ["door"]), ("Gandhi Street, Velachery 600042", ["door"]),
                           ("12 Gandhi Street", ["area"]), ("12 Gandhi Street, Chennai", ["area"]), ("12, Lake Apartments, near the temple", ["area"]),
                           ("", ["door", "area"]), ("Gandhi Street", ["door", "area"])):
        assert address_form.missing(address, worker) == parts, (address, address_form.missing(address, worker))

    day = _future_day(worker).isoformat()
    for n, lang in enumerate(language.ALL):
        record = {**CustomerMemory().load(f"+91900000020{n}"), "language": lang, "turns": [{**PRICE_SHOWN, "at": datetime.now(workers.tz()).isoformat()}]}
        args = {"date": day, "start_time": f"{10 + n}:00", "service": "Fan", "items": ONE_FAN}

        def book(address):
            runner = ToolRunner(worker, record, lang)
            return runner.run("book_job", {**args, "address": address}), runner
        # Also when the AI saved the same address in the profile just before
        ToolRunner(worker, record, lang).run("update_customer_profile", {"address": "Gandhi Street , Adyar"})
        assert record["address"] == "Gandhi Street, Adyar"
        res, runner = book("Gandhi Street, Adyar")
        assert not res["booked"] and runner.finished and language.detect(runner.replies[0]) == lang, runner.replies
        assert "Gandhi Street, Adyar" in context._memory_block(record) and "asked for the missing part" in context._memory_block(record)
        # Answered, or not: booked now, not asked again. The next booking can be asked again
        res, runner = book("12 Gandhi Street, Adyar" if n % 2 else "Gandhi Street, Adyar")
        assert res["booked"] and "address_missing" not in record, res


def test_website_chat():
    with _Site() as site:
        a = site.browser()
        evil = "<img src=x onerror=alert(1)><script>alert(1)</script>"
        assert a.say(evil) == "Hello there" and a.state()["messages"][0]["text"] == evil
        script = (site_pages.PAGES / "chat.js").read_text(encoding="utf-8")
        assert not re.search(r"innerHTML|outerHTML|insertAdjacent|document\.write|eval\(", script)
        # Every text in every language
        for texts in (web.TEXTS, contact_check.TEXTS):
            assert len({frozenset(t) for t in texts.values()}) == 1 and set(texts) == set(language.ALL)
        worker = site.agent.worker
        for lang in language.ALL:
            words = site_pages.texts(worker, lang)
            assert set(words) == set(site_pages.texts(worker, language.ENGLISH)) and not re.search(r"\{(?!n\})", "".join(words.values())), lang
            used = set(re.findall(r'data-t="(\w+)"', (site_pages.PAGES / "chat.html").read_text(encoding="utf-8"))) | set(re.findall(r'\bt\("(\w+)"', script))
            page = a.http.get("/chat", params={"lang": lang}).text
            shown = json.loads(re.search(r'id="data">(.*?)</script>', page, re.S).group(1))["texts"][lang]
            assert used | {"e_door", "e_street", "e_area", "e_pin", "pick_address"} <= set(shown), used - set(shown)
            assert shown["bot"] == "Saatchi" and "Saatchi" in shown["hello"] and "Ravi Kumar" in shown["contact_why"]
            assert f'<html lang="{site_pages.CODES[lang]}">' in page and "{{" not in page and words["panel"] in page
        for lang in (language.TAMIL, language.HINDI):  # nothing on the rate card is left in English letters only
            for v in worker["rate_card"].values():
                assert language.detect(site_pages.word(v["label"], lang)) == lang, v
        for header, lang in (("ta-IN,en;q=0.8", "ta"), ("hi", "hi"), ("fr", "en"), ("", "en")):
            assert f'<html lang="{lang}">' in a.http.get("/chat", headers={"Accept-Language": header}).text

        # Sent twice on a bad connection: one turn
        before, cid = site.model.call_count, "same-id-1"
        a.post("message", text="how much", cid=cid), a.post("message", text="how much", cid=cid)
        assert site.model.call_count == before + 1 and sum(m["text"] == "how much" for m in a.state()["messages"]) == 1

        # The worker's commands, and his way of taking a day off
        records, calls = storage.all_docs("work_records"), site.model.call_count
        for command in ("/done JOB-OLD001 700 ok", "/summary", "/testjob JOB-OLD001", "/paid JOB-OLD001", "/notdone JOB-OLD001"):
            assert "only Ravi Kumar" in a.say(command), command
        assert storage.all_docs("work_records") == records and site.model.call_count == calls
        a.say("naalaiku leave")
        assert not [d for d in storage.all_docs("worker_days") if d.get("leave")]

        # Language: in the page, and with the buttons
        a.post("language", lang="tamil")
        assert a.state()["language"] == "tamil" and "மட்டும்" in a.say("/summary")
        a.say("/language")
        a.tap("हिन्दी")
        assert a.state()["language"] == "hindi" and a.state()["messages"][-1]["buttons"] == []
        a.post("language", 422, lang="klingon")

        # The worker's YES and a reminder appear in the chat, and nothing goes to a stranger on Telegram
        b = site.browser()
        b.contact()
        reply = b.book(site.day, "09:00", quantity=6, total=2100)["messages"][-1]["text"]
        assert "2000" in reply and not storage.all_docs("calendar")
        assert "not answered" in b.book(site.day, "09:00", quantity=6, total=2100)["messages"][-1]["text"]
        tickets = storage.all_docs("worker_inbox")
        assert len(tickets) == 1 and len(site.to_worker("98765 43210 (website, not verified)")) == 1
        approvals.handle_tap(site.call, {"id": "q", "data": f"yes:{tickets[0]['id']}", "from": {"id": 777},
                                         "message": {"chat": {"id": 777}}}, "777", "Ravi Kumar")
        assert "booking is confirmed" in b.state()["messages"][-1]["text"] and len(storage.all_docs("calendar")) == 1  # booked by the YES
        channels.deliver(lambda *_: 1 / 0, b.id, "Reminder")
        assert b.state()["messages"][-1]["text"] == "Reminder"
        assert {c for c, _ in site.sent} <= {"777", "None"}
        b.book(site.day, "15:00", status=409, total=1)  # an old page with another price

        # The worker is asked from the chat before there is a number: the customer sees the form, and the worker gets the number afterwards
        d, model_says = site.browser(), site.model.side_effect
        asks = mock.Mock(args={"kind": "job", "reason": "Site visit", "summary": "Full rewiring", "booking": {"date": "x"}})
        asks.name = "escalate_to_worker"
        words = agent_module.types.Content(role="model", parts=[agent_module.types.Part(text="x")])
        answers = iter([mock.Mock(function_calls=[asks], candidates=[mock.Mock(content=words)]), mock.Mock(function_calls=[], text="Ravi will check.")])
        site.model.side_effect = lambda **_: next(answers)
        said = d.say("How much is full rewiring for my house please?")
        assert "Ravi will check." in said and "so that Ravi Kumar can call you" in said and d.state()["form"] == "contact"
        assert "booking" not in storage.all_docs("worker_inbox")[-1]  # only code may add one
        d.contact(name="Latha", phone="91234 56789")
        assert [t for t in site.to_worker("Full rewiring") if "Latha" in t and "91234 56789" in t] and len(site.to_worker("Full rewiring")) == 2
        site.model.side_effect = model_says

        # The model books too, but never without a number
        c = site.browser()
        function = mock.Mock(args={"date": site.day, "start_time": "4:00 PM", "service": "Fan", "address": "12 Main Road, Adyar", "items": ONE_FAN})
        function.name = "book_job"
        content = agent_module.types.Content(role="model", parts=[agent_module.types.Part(text="x")])
        site.model.side_effect = lambda **_: mock.Mock(function_calls=[function], candidates=[mock.Mock(content=content)])
        count = len(storage.all_docs("calendar"))
        assert "Rs. 350" in c.say("please book it") and c.state()["form"] == "contact" and len(storage.all_docs("calendar")) == count
        assert "booking is confirmed" in c.contact(name="Kumar") and len(storage.all_docs("calendar")) == count + 1

        # Something breaks: a clear answer, and the next message works
        with mock.patch.object(site.agent, "handle_message", side_effect=OSError):
            assert "try again" in c.say("hello again")
        assert c.say("show my bookings").count("JOB-") == 1
        from pymongo.errors import ServerSelectionTimeoutError
        with mock.patch.object(web_chat, "get", side_effect=ServerSelectionTimeoutError("secret address")):
            res = c.http.get("/chat/state")
            assert res.status_code == 503 and "secret" not in res.text
            c.post("message", 503, text="hello")


def test_limit_is_shared_between_workers():
    """One busy worker does not use up the Gemini limit of the others."""
    def new():
        return limits.ModelBudget(clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))

    def as_worker(who, what, *args):
        with workers.acting_for(who):
            return what(*args)

    now, everybody = [0.0], ["ravi", "kumar"]
    with mock.patch.object(limits, "_everybody", lambda: everybody):
        # Telegram: Ravi is busy, and Kumar's first customer still gets an answer
        b = new()
        assert [as_worker("ravi", b.telegram, True) for _ in range(14)] == [True] * 13 + [False]
        assert as_worker("ravi", b.telegram)  # a started answer is finished
        assert as_worker("kumar", b.telegram, True)
        now[0] += 61
        assert as_worker("ravi", b.telegram, True)
        # The only worker is never stopped
        everybody[:] = ["ravi"]
        assert all(as_worker("ravi", b.telegram, True) for _ in range(30))
        everybody[:] = ["ravi", "kumar"]

        # Website, day: 20 requests, 5 kept for each
        b = new()
        with mock.patch.object(limits, "WEB_PER_DAY", 20), mock.patch.object(limits, "WEB_REQUESTS", 99):
            assert sum(as_worker("ravi", b.web, True) for _ in range(17)) == 15
            assert sum(as_worker("kumar", b.web, True) for _ in range(7)) == 5
        # Website, minute: of two who wait, the one with fewer requests goes first
        b = new()
        for _ in range(3):
            assert as_worker("ravi", b.web, True)
        b._waiting["kumar"] = 1
        assert not b._try_web(3, "ravi", everybody) and b._try_web(3, "kumar", everybody)
        b._waiting.clear()
        assert b._try_web(3, "ravi", everybody)

    # A customer above the share is not lost: the message goes to the worker
    _reset_data()
    with mock.patch.object(config, "GEMINI_API_KEY", "test"), mock.patch.object(agent_module.genai, "Client"):
        agent = agent_module.SaatchiAgent()
    passed = []
    with mock.patch.object(limits.model, "telegram", return_value=False):
        agent.handle_message("+555777001", "My fan is broken", pass_on=lambda *a: passed.append(a) or True)
    assert passed and not agent.client.models.generate_content.called
    assert ratings.parse("2 taps good price") is None and ratings.parse("5 super") == (5, "super")


def test_website_limits():
    """Telegram is never stopped by the website, and a customer at a limit can still book and reach the worker."""
    now = [0.0]
    budget = limits.ModelBudget(clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    assert sum(budget.web(True) for _ in range(8)) == 8  # one quick booking needs 8, measured with the real model
    assert now[0] == 0 and budget.web(False) and budget.web(False) and now[0] == 0
    assert not budget.web(False) and now[0] >= limits.WAIT  # the website waits, then gives up
    budget.telegram()  # never waits
    now[0] = 61
    for _ in range(10):
        budget.telegram()
    assert not budget.web(True)  # Telegram is busy, so the website gives way
    now[0] = 200
    with mock.patch.object(limits, "WEB_PER_DAY", 10):
        assert not budget.web(True)
        now[0] += 86400
        assert budget.web(True)

    with _Site() as site:
        # Gemini limit: no number yet, so the message waits for it
        a = site.browser()
        for _ in range(10):
            limits.model.telegram()
        reply = a.say("My fuse box is broken")
        assert "Price and booking" in reply and "mobile number" in reply and a.state()["form"] == "contact" and not site.sent
        assert site.model.call_count == 0
        assert "has received your message" in a.contact()
        got = site.to_worker("My fuse box is broken")
        assert len(got) == 1 and "+91 98765 43210 (website, not verified)" in got[0]
        # With a number: at once. And a whole booking works while the limit is reached
        assert "passed your message to Ravi" in a.say("Also a switch") and site.to_worker("Also a switch")
        assert "booking is confirmed" in a.book(site.day, "10:00")["messages"][-1]["text"] and site.model.call_count == 0
        # Telegram works all the time
        site.agent.handle_message("+555123456", "hi")
        assert site.model.call_count == 1

        # Telegram is down: never say that it was passed on
        b = site.browser()
        b.contact(name="Kumar")
        site.works = False
        reply = b.say("please help me")
        assert "passed" not in reply and "again" in reply
        site.works = True

    with _Site() as site:
        # Too many messages of one customer
        a = site.browser()
        a.contact()
        with mock.patch.object(limits, "WEB_REQUESTS", 99):
            replies = [a.say(f"question {n}") for n in range(15)]
        assert replies[:10] == ["Hello there"] * 10 and site.model.call_count == 10, replies
        assert all("Too many messages" in r for r in replies[10:])
        assert sum("has received" in r for r in replies) == len(site.to_worker("question")) == 3  # he is not flooded
        assert all("did not reach" in r for r in replies[13:])
        assert "booking is confirmed" in a.book(site.day, "10:00")["messages"][-1]["text"]
        # Another customer does not notice
        with mock.patch.object(limits, "model", limits.ModelBudget()):
            assert site.browser().say("hi") == "Hello there"
        # A day's limit, from the saved chat
        with mock.patch.object(web, "PER_DAY", 0):
            assert "Too many" in site.browser().say("hi")

    with _Site() as site:
        # A second message while the first is being answered
        a, go, seen = site.browser(), threading.Event(), threading.Event()
        a.post("language", lang="english")

        def slow(**_):
            seen.set()
            go.wait(5)
            return mock.Mock(function_calls=[], text="Done")
        site.model.side_effect = slow
        thread = threading.Thread(target=a.say, args=("first",), kwargs={"cid": "the-first-1"})
        thread.start()
        seen.wait(5)
        assert "wait" in a.post("message", 409, text="second")["detail"]
        a.post("message", text="first", cid="the-first-1")  # the page lost the connection and sends it again
        go.set()
        thread.join(5)
        assert [m["text"] for m in a.state()["messages"]] == ["first", "Done"] and site.model.call_count == 1


def test_website_after_the_job():
    """Done, CONFIRM, invoice, PAID and rating in the website chat, and the invoice only for its own customer."""
    with _Site() as site, mock.patch.object(config, "UPI_ID", "ravi@upi"):
        a, b = site.browser(), site.browser()
        a.contact(), b.contact(name="Kumar")
        a.book(site.day, "10:00"), b.book(site.day, "14:00")
        job, other = (next(e["id"] for e in storage.all_docs("calendar") if e["phone"] == c.id) for c in (a, b))
        link = f"/chat/invoice/{job}.pdf"

        def ravi(text):
            assert telegram_bot.handle_command("777", "777", text, "Ravi Kumar")
        assert "only Ravi" in a.say(f"PAID {job}")  # nothing to pay yet
        ravi(f"/done {job} 700 2 fans fitted")
        done = a.state()["messages"][-1]
        assert "CONFIRM" in done["text"] and "2 fans fitted" in done["text"] and datetime.fromisoformat(done["at"])
        assert a.http.get(link).status_code == 404  # not confirmed yet
        # Nobody else can confirm it
        b.say("CONFIRM")
        assert storage.get("work_records", job)["status"] == "awaiting_confirmation"

        calls = site.model.call_count
        new = a.post("message", text="confirm", cid="confirm-1", after=done["n"])["messages"]
        assert a.post("message", text="confirm", cid="confirm-1")["messages"][-1] == new[-1]  # sent twice
        pdf, text = new[-2:]
        assert pdf["invoice"] == job and "above" in text["text"] and "ravi@upi" in text["text"] and not text["invoice"]
        res = a.http.get(link)
        assert res.status_code == 200 and res.content.startswith(b"%PDF") and res.headers["cache-control"] == "no-store"
        assert f"INV-{job}.pdf" in res.headers["content-disposition"]
        shutil.rmtree(post_job.INVOICES_DIR)  # a new deploy on Render
        assert a.http.get(link).content.startswith(b"%PDF")
        for browser in (b, site.browser()):
            assert browser.http.get(link).status_code == 404
        assert a.http.get(f"/chat/invoice/{other}.pdf").status_code == a.http.get("/chat/invoice/JOB-OLD001.pdf").status_code == 404

        # PAID asks Ravi, once. Only his own PAID counts
        assert "I told Ravi" in a.say("paid") and "I told Ravi" in a.say(f"PAID {job}")
        assert len(site.to_worker(f"PAID {job}")) == 1 and not storage.get("work_records", job)["paid"]
        ravi(f"PAID {job}")
        assert "rating" in a.state()["messages"][-1]["text"] and storage.get("work_records", job)["paid"]
        assert "5/5" in a.say("5 Super work") and storage.get("work_records", job)["review"] == "Super work"
        stats = post_job.get_profile_stats()
        assert stats["avg_rating"] == 5 and stats["review_count"] == 1
        assert site.model.call_count == calls and {c for c, _ in site.sent} <= {"777", "None"}
        assert a.say("paid") == "Hello there"  # nothing to pay any more: normal conversation

        # In the chosen language, and a reminder waits in the chat
        b.post("language", lang="tamil")
        start = datetime.fromisoformat(storage.get("calendar", other)["start"])
        assert reminders.send_due(lambda c, t: 1 / 0, start - timedelta(hours=1)) == 1
        assert other in b.state()["messages"][-1]["text"] and language.detect(b.state()["messages"][-1]["text"]) == "tamil"
        ravi(f"/done {other} 350")
        assert language.detect(b.state()["messages"][-1]["text"]) == "tamil"
        assert "PAID" in b.say("CONFIRM") and language.detect(b.say("PAID")) == "tamil"


def test_mobile_numbers():
    for raw in ("9876543210", "+91 98765 43210", "919876543210", "09876543210", "98765-43210", "९८७६५४३२१०", "௯௮௭௬௫௪௩௨௧௦"):
        assert contact_check.mobile(raw) == "+919876543210", raw
    for raw in ("", "987654321", "98765432101", "1234567890", "+91 1234567890", "9876543210 x", "+1 98765", "+0 9876543210"):
        assert contact_check.mobile(raw) is None, raw
    for raw in ("+65 9123 4567", "0065 91234567", "+65-9123-4567"):
        assert contact_check.mobile(raw) == "+6591234567", raw
    assert contact_check.mobile("07400 123456", "GB") == contact_check.mobile("+44 7400 123456") == "+447400123456" and contact_check.mobile("020 7946 0958", "GB") is None
    assert contact_check.mobile("(415) 555-2671", "US") == "+14155552671" and contact_check.spaced("+447400123456") == "+44 7400 123456"
    # Telegram leaves out the "+". A Singapore number has ten digits too, and must not become somebody's number in India
    assert contact_check.shared("6591234567", own=True) == "+6591234567" and contact_check.shared("919876543210", own=True) == "+919876543210"
    assert contact_check.shared("98765 43210", own=False) == "+919876543210"


def test_hindi_ratings():
    for text, expected in (("5 बहुत अच्छा काम", (5, "बहुत अच्छा काम")), ("4 बढ़िया", (4, "बढ़िया")), ("1 बेकार", (1, "बेकार")),
                           ("5 bahut accha kaam", (5, "bahut accha kaam"))):
        assert ratings.parse(text) == expected, text
    for text in ("2 पंखे ठीक करने हैं", "2 पंखे खराब हैं", "3 अच्छे पंखे चाहिए", "4 बजे आइए", "2 fan lagana hai", "3 स्विच बदलना है"):
        assert ratings.parse(text) is None, text


def test_invoice_pdf_stays_in_english():
    """The PDF cannot draw Tamil and Hindi letters correctly, so none may reach it."""
    for value, expected in (("Meena", "Meena"), ("மீனா", "X"), ("12, காந்தி Street", "X"), ("मीना", "X"), ("", "X"), (None, "X"),
                            ("2 fans ₹700 👍", "2 fans Rs. 700")):
        assert post_job._pdf_text(value, "X") == expected, value
    _reset_data()
    drawn = []

    class Canvas(post_job.canvas.Canvas):
        def drawString(self, x, y, text, *args, **kwargs):
            drawn.append(text)
            return super().drawString(x, y, text, *args, **kwargs)
    storage.add("customers", {**CustomerMemory().load("+555"), "name": "மீனா", "language": "hindi", "jobs": [
        {"job_id": "JOB-A", "service": "पंखा", "address": "காந்தி தெரு"}]})
    post_job.create_work_record("JOB-A", 700, "வேலை முடிந்தது")
    with mock.patch.object(post_job.canvas, "Canvas", Canvas):
        handled, message, pdf = post_job.handle_customer_post_job_reply("555", "CONFIRM")
    page = " ".join(drawn)
    assert handled and page.isascii() and "JOB-A" in page and "Rs. 700" in page and "Electrical Service" in page, page
    assert language.detect(message) == "hindi"
    assert storage.get("work_records", "JOB-A")["customer_name"] == "மீனா"  # only the PDF is different


def test_language_through_the_bot_loop():
    """/start -> tap -> a message the agent cannot answer, in one real run of the bot."""
    _reset_data()
    sent, polls = [], []
    chat = {"chat": {"id": 555}, "from": {"id": 555}}
    updates = [{"update_id": 1, "message": {**chat, "text": "/start"}},
               {"update_id": 2, "callback_query": {"id": "q", "from": {"id": 555}, "data": "lang:hindi",
                                                   "message": {"message_id": 5, "chat": {"id": 555}}}},
               {"update_id": 3, "message": {**chat, "text": "Please come tomorrow morning"}},
               {"update_id": 4, "message": {**chat, "text": "/language"}}]

    def call(method, **params):
        if method == "getUpdates":
            polls.append(1)
            if len(polls) > 1:
                raise KeyboardInterrupt
            return {"result": updates}
        if method == "sendMessage":
            sent.append(params)
        return {"result": {}}
    fake = mock.MagicMock()
    fake.return_value.worker, fake.return_value.new_jobs = {"name": "Ravi"}, []
    fake.return_value.handle_message.side_effect = TimeoutError()
    with mock.patch.multiple(telegram_bot, call=call, TOKEN="x", WORKER_CHAT_ID="777", SaatchiAgent=fake,
                             genai=mock.MagicMock()), mock.patch.object(reminders, "run_forever"):
        try:
            telegram_bot.main()
        except KeyboardInterrupt:
            pass
    assert [language.detect(p["text"]) for p in sent] == ["tamil", "hindi", "hindi", "tamil"], sent
    assert "reply_markup" in sent[0] and "reply_markup" in sent[3]
    fake.return_value.handle_message.assert_called_once()  # /start and /language do not reach the AI


class _Bot:
    """The real bot loop with real storage. The AI model never answers, so every message goes to the worker, 777."""

    def __init__(self):
        with mock.patch.object(config, "GEMINI_API_KEY", "test"), mock.patch.object(agent_module.genai, "Client"):
            self.agent = agent_module.SaatchiAgent(telegram_bot.pass_to_worker)
        self.agent.client.models.generate_content = mock.Mock(side_effect=TimeoutError())
        self.calls, self.errors, self.voice = [], {}, "voice words"

    def call(self, method, **p):
        if method == "getUpdates":
            if not self.updates:
                raise KeyboardInterrupt
            return {"result": [{"update_id": 1, **self.updates.pop(0)}]}
        if str(p.get("chat_id")) in self.errors:
            raise self.errors[str(p["chat_id"])]
        self.calls.append((method, str(p.get("chat_id")), p))
        return {"ok": True, "result": {}}

    def run(self, **update) -> list:
        """One update. Returns [(chat, text)] of the messages that were sent."""
        self.calls, self.updates = [], [update]
        with mock.patch.multiple(telegram_bot, call=self.call, TOKEN="x", WORKER_CHAT_ID="777", SaatchiAgent=lambda *_: self.agent,
                                 genai=mock.MagicMock(), transcribe_voice=lambda *_: self.voice), \
                mock.patch.object(reminders, "run_forever"):
            try:
                telegram_bot.main()
            except KeyboardInterrupt:
                pass
        return [(chat, p["text"]) for method, chat, p in self.calls if method == "sendMessage"]

    def say(self, user, text="", **more):
        content = {"text": text} if text else {"voice": {"file_id": "f"}}
        return self.run(message={"message_id": 5, "chat": {"id": user}, "from": {"id": user, "first_name": f"User{user}"}, **content, **more})

    def buttons(self) -> dict:
        """{text: data} of the worker's newest buttons."""
        found = [p["reply_markup"] for _, chat, p in self.calls if chat == "777" and "reply_markup" in p]
        return {b["text"]: b["callback_data"] for row in json.loads(found[-1])["inline_keyboard"] for b in row} if found else {}

    def tap(self, data, user=777, chat=None):
        return self.run(callback_query={"id": "q", "data": data, "from": {"id": user}, "message": {"message_id": 9, "chat": {"id": chat or user}}})

    def note(self):
        return [p["text"] for method, _, p in self.calls if method == "answerCallbackQuery"][-1]


def test_late_change_is_decided_by_the_worker():
    """The live bug of 1 January: a move less than 2 hours before was only passed on, every later message got the same
    answer again, and the worker's alert was sent to the customer as the reply."""
    def model(*steps):
        """Each step: the model's text, or (tool, arguments)."""
        limits.model = limits.ModelBudget(sleep=lambda s: None)  # _Site puts the old one back
        answers = []
        for step in steps:
            functions = [] if isinstance(step, str) else [mock.Mock(args=step[1])]
            for function in functions:
                function.name = step[0]
            content = agent_module.types.Content(role="model", parts=[agent_module.types.Part(text="x")])
            answers.append(mock.Mock(function_calls=functions, candidates=[mock.Mock(content=content)], text=step if isinstance(step, str) else ""))
        return answers

    with _Site() as site:
        a = site.browser()
        a.book(site.day, "10:00", service="fan_repair", quantity=1, total=300)
        a.contact(name="Bhavesh")
        job = storage.all_docs("calendar")[0]
        soon = datetime.now(workers.tz()) + timedelta(minutes=70)
        late = {**job, "start": soon.isoformat(), "end": (soon + timedelta(hours=1)).isoformat(), "date": soon.date().isoformat()}
        bot = _Bot()

        def now():
            return storage.get("calendar", job["id"])

        def reset():
            storage.add("calendar", late)

        def ask(time="09:00", message="Move it"):
            """Returns (reply, the worker's new requests with their buttons)."""
            sent = []
            site.model.side_effect = model(("reschedule_booking", {"job_id": job["id"], "date": site.day, "start_time": time}), "Which other time?")
            with mock.patch.object(telegram_bot, "call", lambda method, **p: sent.append(p) or {"ok": True}):
                reply = a.say(message)
            return reply, [({b["text"]: b["callback_data"] for row in json.loads(p["reply_markup"])["inline_keyboard"] for b in row}, p["text"])
                           for p in sent if "KEKKURAANGA" in p["text"]]

        def new_texts(before):
            return [m["text"] for m in a.state()["messages"] if m["n"] > before]

        def last():
            return a.state()["messages"][-1]["n"]

        # Asked once, with buttons
        reset()
        reply, requests = ask()
        assert "less than 2 hours" in reply and "answer will come in this chat" in reply and len(requests) == 1
        first, text = requests[0]
        assert {"✅ YES", "❌ NO", "💬 Reply"} == set(first) and "Move to" in text and "9:00 AM" in text and "98765 43210" in text
        assert "YES / NO-ku wait panraanga (1)" in worker_day.inquiries_text(datetime.now(workers.tz()))

        # The next message gets its own answer, also when the model repeats the old request
        site.model.side_effect = model(("reschedule_booking", {"job_id": job["id"], "date": site.day, "start_time": "09:00"}),
                                       "Yes, I have your address.")
        assert a.say("Ok! U know my address") == "Yes, I have your address."
        # Without the model's answer: the truth, and the worker is not asked again
        before = len(storage.all_docs("worker_inbox"))
        site.model.side_effect = model(("reschedule_booking", {"job_id": job["id"], "date": site.day, "start_time": "09:00"})) + [TimeoutError()]
        assert "already asked Ravi Kumar" in a.say("Ok?") and len(storage.all_docs("worker_inbox")) == before

        # The bot's own text, copied as the answer, never reaches the customer
        alert, n = bot.tap(first["💬 Reply"])[0][1], last()
        assert "copy" in bot.say(777, alert)[0][1] and not bot.buttons() and last() == n
        assert "Idha anuppalaama" in bot.say(777, "Yes, I know it")[0][1]
        bot.tap(bot.buttons()["✅ Anuppu"])
        assert new_texts(n) == ["Yes, I know it"]

        # Only the worker may say YES. Then it is moved, the customer hears it once, and a second tap does nothing
        bot.tap(first["✅ YES"], user=555)
        assert now()["start"] == late["start"]
        n = last()
        bot.tap(first["✅ YES"])
        assert now()["start"][:16] == f"{site.day}T09:00" and "maathitten" in bot.note()
        bot.tap(first["❌ NO"])
        telegram_bot.send_waiting()
        heard = new_texts(n)
        assert len(heard) == 1 and "booking is moved" in heard[0] and "9:00 AM" in heard[0], heard
        assert "moved_by" not in now() and "said YES" in context._memory_block(storage.get("customers", a.id))

        # NO: it stays, and the customer hears that. The same wish afterwards asks the worker again
        reset()
        no, n = ask()[1][0][0], last()
        bot.tap(no["❌ NO"])
        assert now()["start"] == late["start"] and ["cannot change this" in t and job["id"] in t for t in new_texts(n)] == [True]
        again = ask()[1]
        assert len(again) == 1

        # Another time: the old request is closed
        newer = ask("11:00", "No, 11 please")[1]
        bot.tap(again[0][0]["✅ YES"])
        assert now()["start"] == late["start"] and "Pudhu message" in bot.note()

        # The time was taken before YES: nothing changes, and both are told
        other = calendar_tool.book(site.agent.worker, PHONE, site.day, "11:00", 1, "Fan", "Adyar", "")["job_id"]
        n = last()
        bot.tap(newer[0][0]["✅ YES"])
        assert now()["start"] == late["start"] and "free illa" in bot.note()
        assert ["not free any more" in t for t in new_texts(n)] == [True]
        assert "Waiting for" not in context._memory_block(storage.get("customers", a.id))
        # A time that is not free is never asked about
        reply, requests = ask("11:00")
        assert reply == "Which other time?" and not requests and bookings.cancel(PHONE, other)

        # Changed meanwhile by somebody else: YES does nothing
        stale = ask("12:00")[1][0][0]
        storage.update("calendar", {**now(), "start": job["start"], "end": job["end"], "date": job["date"]})
        bot.tap(stale["✅ YES"])
        assert now()["start"] == job["start"] and "idhukkulla maariduchu" in bot.note()

        # Cancel, asked twice and answered after the job's time has begun
        reset()
        for expected in ("less than 2 hours", "already asked"):
            site.model.side_effect = model(("cancel_booking", {"job_id": job["id"]})) + [TimeoutError()]
            assert expected in a.say("Cancel it please")
        doc = storage.all_docs("worker_inbox")[-1]
        assert doc["change"]["new_start"] == ""
        begun = (datetime.now(workers.tz()) - timedelta(minutes=5)).isoformat()
        storage.update("calendar", {**now(), "start": begun})
        storage.update("worker_inbox", {**doc, "change": {**doc["change"], "start": begun}})
        n = last()
        bot.tap(f"yes:{doc['id']}")
        telegram_bot.send_waiting()
        assert now()["status"] == "cancelled" and "cancelled_by" not in now()
        assert ["booking is cancelled" in t for t in new_texts(n)] == [True]

    for lang in language.ALL:
        for kind in (bookings.WAITING, bookings.REFUSED, bookings.SLOT_NOT_FREE):
            text = bookings.asked_text(kind, lang, "Ravi", {"id": "JOB-1", "service": "Fan", "start": "2027-01-05T11:00:00+05:30"}, "2027-01-06T09:00:00")
            assert "JOB-1" in text and "Ravi" in text and "{" not in text and language.detect(text) == lang, text


def test_worker_replies_on_telegram():
    _reset_data()
    (config.DATA_DIR / "work_records.json").unlink()
    bot = _Bot()
    for user, lang in ((55500501, "english"), (55500502, "tamil")):  # the same name, to be told apart by their message
        storage.add("customers", {**CustomerMemory().load(f"+{user}"), "name": "Kumar", "language": lang})
    bot.say(55500501, "Is my fan ready?")
    first = bot.buttons()["💬 Reply"]
    bot.say(55500502, "Switch broken")
    second = bot.buttons()["💬 Reply"]
    assert first != second

    # Nobody waits for an answer: normal chat, also for the worker. Only the worker can use the button
    assert not any(c in ("55500501", "55500502") for c, _ in bot.say(777, "hello"))
    for user, chat in ((55500501, 55500501), (55500501, 777), (777, 55500501)):
        assert not bot.tap(first, user, chat) and "Worker mattum" in bot.note()
    assert not storage.get("worker_replies", "waiting")

    # Ask, write, see it, send it. Another customer's message in between changes nothing
    (to, ask), = bot.tap(first)
    assert to == "777" and "Customer: Kumar" in ask and "Is my fan ready?" in ask and "website" not in ask
    assert "SAATCHI WORKER SUMMARY" in bot.say(777, "/summary")[0][1]  # commands still work
    bot.say(55500502, "Please come fast")
    (to, shown), = bot.say(777, "Yes, ready. Come at 5")
    assert to == "777" and "Is my fan ready?" in shown and "Yes, ready. Come at 5" in shown and "Please come" not in shown
    send = bot.buttons()
    # The worker taps Reply on the other customer before sending: the first answer still goes to the first customer
    bot.tap(second)
    tomorrow = "Tomorrow I will come"
    bot.say(777, tomorrow)
    other = bot.buttons()
    for user, chat in ((55500501, 55500501), (55500501, 777), (777, 55500501)):
        assert not bot.tap(send["✅ Anuppu"], user, chat)
    assert bot.tap(send["✅ Anuppu"]) == [("55500501", "💬 Message from Ravi Kumar:\n\nYes, ready. Come at 5")]
    assert any(m == "editMessageText" and "✅ Anuppiten" in p["text"] and "Is my fan ready?" in p["text"] for m, _, p in bot.calls)
    assert not bot.tap(send["✅ Anuppu"]) and "already" in bot.note()  # once only
    assert not bot.tap(send["❌ Vendaam"]) and "already" in bot.note()
    assert bot.tap(other["✅ Anuppu"]) == [("55500502", f"💬 Ravi Kumar அனுப்பிய செய்தி:\n\n{tomorrow}")]

    # The AI knows what the worker wrote, for that customer only
    memory = {u: context._memory_block(CustomerMemory().load(f"+{u}")) for u in (55500501, 55500502)}
    assert "Yes, ready. Come at 5" in memory[55500501] and tomorrow not in memory[55500501] and tomorrow in memory[55500502]
    assert not any("Come at 5" in t["text"] for t in CustomerMemory().load("+55500501")["turns"])

    # A voice note, and "no". The next message is normal again
    bot.tap(first)
    assert "Unga badhil:\nvoice words" in bot.say(777)[0][1]
    assert not bot.tap(bot.buttons()["❌ Vendaam"]) and bot.note() == "Anuppala."
    assert "anuppalaama" not in str(bot.say(777, "hello"))

    # "naalaiku leave" after Reply is an answer, not a leave day. Too long is not cut but refused
    bot.tap(first)
    assert "2500" in bot.say(777, "x" * 2501)[0][1]
    assert "anuppalaama" in bot.say(777, "naalaiku leave")[0][1] and not any(d.get("leave") for d in storage.all_docs("worker_days"))

    # No connection: said so, and the same button works later. Blocked bot: said so
    send = bot.buttons()["✅ Anuppu"]
    for error, note in ((TimeoutError(), "pogala"), (None, "Anuppiten.")):
        bot.errors = {"55500501": error} if error else {}
        sent = bot.tap(send)
        assert note in bot.note() and len(sent) == (not error), (sent, bot.note())
    bot.tap(first)
    bot.say(777, "one more")
    bot.errors = {"55500501": urllib.error.HTTPError("", 403, "", None, None)}
    assert not bot.tap(bot.buttons()["✅ Anuppu"]) and "Poga mudiyala" in bot.note()
    bot.errors = {}

    # Forgotten for more than an hour: nothing is prepared, and the worker is told
    bot.tap(first)
    late = bot.say(777, "naalaiku varen", date=int(datetime.now().timestamp()) + 3700)
    assert "edhuvum anuppala" in late[0][1] and not any("anuppalaama" in t for _, t in late)
    assert "edhuvum anuppala" not in str(bot.say(777, "hello"))

    # A voice note that could not be read, and requests with YES / NO, have the button too
    with mock.patch.multiple(telegram_bot, call=bot.call, TOKEN="x", WORKER_CHAT_ID="777"):
        bot.calls = []
        assert telegram_bot.pass_voice_to_worker(55500501, {"message_id": 5}) and "💬 Reply" in bot.buttons()
    ToolRunner(bot.agent.worker, CustomerMemory().load("+55500502")).run("escalate_to_worker", {"kind": "job", "reason": "r", "summary": "Rewiring"})
    bot.say(55500501, "hi")
    job = [json.loads(p["reply_markup"]) for _, _, p in bot.calls if "UNGA OK" in p.get("text", "")][0]["inline_keyboard"]
    assert [[b["text"] for b in row] for row in job] == [["✅ YES", "❌ NO"], ["💬 Reply"]]
    assert "Rewiring" in bot.tap(job[1][0]["callback_data"])[0][1]
    assert bot.tap(job[0][0]["callback_data"])[0][0] == "55500502"  # YES still works

    # WhatsApp cannot be written to yet, and without the database there is no button. The message arrives anyway
    with mock.patch.multiple(telegram_bot, call=bot.call, TOKEN="x", WORKER_CHAT_ID="777"):
        bot.calls = []
        assert telegram_bot.pass_to_worker("Meena", "", "hi", "whatsapp:+919876543210") and not bot.buttons()
        with mock.patch.object(storage, "add", side_effect=TimeoutError()):
            assert telegram_bot.pass_to_worker("Meena", "", "hi", "+55500501") and not bot.buttons()
        assert all("neradiya" in p["text"] for _, _, p in bot.calls) and len(bot.calls) == 2


def test_worker_is_asked_once():
    """The AI model asks the worker and then fails: one alert, and the customer hears that it was passed on."""
    words = agent_module.types.Content(role="model", parts=[agent_module.types.Part(text="x")])
    user = 55500501
    for kind, danger in (("job", False), ("emergency", True)):
        for end in (TimeoutError(), mock.Mock(function_calls=[], text="")):
            _reset_data()
            bot = _Bot()
            asks = mock.Mock(args={"kind": kind, "reason": "Site visit", "summary": "Full house rewiring"})
            asks.name = "escalate_to_worker"
            bot.agent.client.models.generate_content = mock.Mock(side_effect=[mock.Mock(function_calls=[asks], candidates=[mock.Mock(content=words)]), end])
            with mock.patch.object(contact_check, "ASKED", (channels.WEB, channels.TELEGRAM)):
                sent = bot.say(user, "I want rewiring for my whole house")
            alerts_sent = [t for c, t in sent if c == "777" and "Reason: Site visit" in t]
            answer, = [t for c, t in sent if c == str(user) and "I have asked Ravi Kumar about this: Full house rewiring." in t]
            assert len(sent) == 2 and len(alerts_sent) == 1 and len(storage.all_docs("worker_inbox")) == 1, sent
            assert ("emergency number" in answer) == danger and "could not finish" not in answer
            assert "can call you" in answer, answer
    _reset_data()
    bot = _Bot()  # nothing was asked: the message itself is passed on, as before
    sent = bot.say(55500501, "I want rewiring for my whole house")
    assert [("BOT-AALA" in t, "could not finish" in t) for _, t in sent] == [(True, False), (False, True)]


def test_translation_between_customer_and_worker():
    """Each reads their own language, the original is always there, and a wrong number never goes out."""
    _reset_data()
    asked, answers = [], []

    def model(prompt):
        asked.append(prompt)
        found = answers.pop(0)
        if isinstance(found, Exception):
            raise found
        return found
    user, bot = 55500501, _Bot()
    storage.add("customers", CustomerMemory().load(f"+{user}"))
    with mock.patch.object(translate, "_ask", model), mock.patch.object(config, "GEMINI_API_KEY", "test"):
        answers[:] = [{"same": False, "text": "Fan 2 naala odala"}]
        shown = dict(bot.say(user, "El ventilador no funciona hace 2 dias"))["777"]
        assert "Unga language-la: Fan 2 naala odala" in shown and "Message: El ventilador" in shown and "Tanglish" in asked[-1]
        reply = bot.buttons()["💬 Reply"]
        assert "Fan 2 naala odala" in bot.tap(reply)[0][1]
        answers[:] = [{"same": False, "text": "Voy manana a las 9:00 AM, 700"}]
        shown = bot.say(777, "naalaiku 9:00 AM varen, 700")[0][1]
        assert "Unga badhil:\nnaalaiku 9:00 AM" in shown and "Customer-ku ippadi pogum:\nVoy manana" in shown and "El ventilador" in asked[-1]
        buttons = bot.buttons()
        (to, sent), = bot.tap(buttons["✅ Anuppu"])
        assert to == str(user) and "Voy manana a las 9:00 AM, 700\n\n" in sent and sent.endswith("Original:\nnaalaiku 9:00 AM varen, 700"), sent
        assert not bot.tap(buttons["Translate illaama"])  # once only
        assert "naalaiku 9:00 AM" in context._memory_block(CustomerMemory().load(f"+{user}"))

        def answer(text, *found):
            answers[:] = found
            bot.tap(reply)
            return bot.say(777, text)[0][1]
        answer("naan varen", {"same": False, "text": "Ya voy"})
        assert "Ya voy" not in bot.tap(bot.buttons()["Translate illaama"])[0][1]
        for found in ({"same": False, "text": "Cuesta 900"}, {"same": False, "text": "Cuesta " + "x" * 400 + " 700"}, {"same": False}, [], TimeoutError()):  # a wrong price, or no answer
            shown = answer("700 aagum sir", found)
            assert "Translate panna mudiyala" in shown and "Cuesta" not in shown and "Translate illaama" not in bot.buttons(), found
        assert bot.tap(bot.buttons()["✅ Anuppu"])[0][1].endswith("\n\n700 aagum sir")
        assert "mudiyala" not in answer("okay sir", {"same": True}) and "Translate illaama" not in bot.buttons()
        assert "mudiyala" in answer("naan varen " * 100)  # too long

        # No question to the model where the code is sure. The chosen language counts, not the one they write in
        count = len(asked)
        assert translate.for_worker("விசிறி ஓடல") == translate.for_worker("fan odala, naalaiku varuveengala") == translate.for_worker("12, 5") == translate.Result()
        assert translate.for_customer("நாளை வருகிறேன்", {"language": "tamil"}) == translate.Result() and len(asked) == count
        answers[:] = [{"same": False, "text": "कल आऊँगा"}]
        assert translate.for_customer("naalaiku varen", {"language": "hindi", "turns": [{"role": "user", "text": "Is my fan ready?"}]}).text == "कल आऊँगा"
        assert "Hindi" in asked[-1] and "Is my fan" not in asked[-1]
        with mock.patch.object(workers, "reads", lambda: "english"):
            assert translate.for_worker("When is my fan ready?") == translate.Result()
            answers[:] = [{"same": False, "text": "Hello"}]
            assert translate.for_worker("மதிய வணக்கம்").text == "Hello" and "simple English" in asked[-1]
    assert translate.for_worker("El ventilador no funciona") == translate.Result()  # no key, as in these tests


def test_worker_replies_on_the_website():
    with _Site() as site:
        a, b = site.browser(), site.browser()
        site.model.side_effect = TimeoutError()
        for browser, name in ((a, "Meena"), (b, "Kumar")):
            browser.say(f"Question of {name}")
            browser.contact(name=name)
        before = {x: len(x.state()["messages"]) for x in (a, b)}
        bot = _Bot()
        doc = next(d for d in storage.all_docs("worker_inbox") if d["summary"] == "Question of Meena")
        assert doc["customer_phone"] == a.id
        ask = bot.tap(f"reply:{doc['id']}")[0][1]
        assert "Meena" in ask and "98765 43210" in ask and "chat page-a open pannumbodhu" in ask
        assert "chat page-a open pannumbodhu" in bot.say(777, "I will come <b>today</b>")[0][1]
        assert len(a.state()["messages"]) == before[a]  # not before the tap
        assert not bot.tap(bot.buttons()["✅ Anuppu"])  # nothing goes to a Telegram chat
        new = a.state()["messages"][before[a]:]
        assert [(m["kind"], m["text"]) for m in new] == [("worker", "I will come <b>today</b>")]
        assert len(b.state()["messages"]) == before[b]
        page = json.loads(re.search(r'id="data">(.*?)</script>', a.http.get("/chat").text, re.S).group(1))
        assert {lang: t["worker"] for lang, t in page["texts"].items()} == {
            lang: worker_reply.FROM_WORKER[lang].format(worker="Ravi Kumar") for lang in language.ALL}


KUMAR = {"id": "kumar", "active": True, "chat_id": "888", "upi_id": "kumar@bank", "name": "Kumar", "business": "Kumar Plumbing", "trade": "Plumber",
         "area": "Tambaram", "working_hours": {"start": "08:00", "end": "20:00", "days": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]},
         "rate_card": {"tap_fix": {"label": "Tap repair", "price": 250, "unit": "tap"}}, "needs_site_visit": ["new bathroom"],
         "auto_approve_limit": 1000, "knowledge": "## Tap\nTap repair Rs 250"}


def _check_workers():
    """Ravi and Kumar have the same customer. Neither sees or changes what belongs to the other."""
    storage.outside = None
    calls, day, customer = [], (date.today() + timedelta(days=7)), "+919000000077"
    while day.strftime("%a") == "Sun":
        day += timedelta(days=1)
    day = day.isoformat()

    def call(method, **params):
        calls.append((str(params["chat_id"]), params["text"]))
        return {"ok": True}

    def texts(chat):
        return [t for c, t in calls if c == chat]

    for forgotten in (lambda: storage.all_docs("calendar"), lambda: storage.get("customers", customer), workers.current, workers.upi_id,
                      lambda: storage.add("calendar", {"id": "JOB-X"}), lambda: storage.find_customer_by_job("JOB-X")):
        try:
            forgotten()
            raise AssertionError("worked without a worker")
        except storage.NoWorker:
            pass
    for bad in ("", "../x", "a/b", "Ravi", "x" * 60):
        try:
            with workers.acting_for(bad):
                raise AssertionError(bad)
        except ValueError:
            pass

    storage.add("workers", KUMAR)
    storage.add("workers", {**KUMAR, "id": "waiting", "active": False, "chat_id": "999"})
    assert workers.active_ids() == ["ravi", "kumar"]
    jobs = {}
    with mock.patch.object(config, "UPI_ID", "ravi@bank"), mock.patch.multiple(telegram_bot, call=call, TOKEN="x", WORKER_CHAT_ID="777"):
        for who, name in (("ravi", "Ravi Kumar"), ("kumar", "Kumar")):
            with workers.acting_for(who):
                assert workers.current()["name"] == name and workers.upi_id() == f"{who}@bank"
                # The same customer and the same hour: each has his own calendar
                job = calendar_tool.book(workers.current(), customer, day, "10:00", 1, f"Work of {who}", "Adyar", "")
                assert job["booked"], job
                jobs[who] = job["job_id"]
                record = CustomerMemory().load(customer)
                assert record["jobs"] == [] and record["name"] is None
                record["name"] = f"Meena of {who}"
                bookings.sync_jobs(record)
                CustomerMemory().save(record)
                telegram_bot.notify_worker("hello", [jobs[who]])
                runner = ToolRunner(workers.current(), record)
                runner.run("escalate_to_worker", {"kind": "job", "reason": "r", "summary": f"Big work of {who}"})
        assert len(texts("777")) == len(texts("888")) == 1 and "Work of ravi" in texts("777")[0] and "Work of kumar" in texts("888")[0]

        for who, other in (("ravi", "kumar"), ("kumar", "ravi")):
            with workers.acting_for(who):
                theirs = jobs[other]
                assert [e["id"] for e in bookings.upcoming(customer)] == [jobs[who]]
                record = storage.get("customers", customer)
                assert record["_id"] == customer and record["name"] == f"Meena of {who}" and [j["job_id"] for j in record["jobs"]] == [jobs[who]]
                # Every way to reach the other one's booking, also with the key as it is in the database
                for key in (theirs, f"{other}/{theirs}", f"/{theirs}"):
                    assert storage.get("calendar", key) is None and storage.find_customer_by_job(key) is None
                    assert not storage.change_if("calendar", key, {}, {"status": "cancelled"}) and not storage.claim("calendar", key, "x")
                    storage.release("calendar", key, "booked_at")
                    storage.update("calendar", {"id": key, "status": "cancelled"})
                    assert bookings.cancel(customer, key)["result"] == bookings.NOT_FOUND
                    assert "kedaikala" in worker_day.close_not_done(key)
                assert {"_w", "_seq"}.isdisjoint(storage.get("calendar", jobs[who]))
        for who in jobs:
            with workers.acting_for(who):
                event = storage.get("calendar", jobs[who])
                assert event["status"] == "booked" and event["booked_at"] and "x" not in event

        # Requests, reminders and the summary: each worker's own, and nothing for a worker who is not approved yet
        calls.clear()
        workers.for_each(telegram_bot.send_waiting)
        assert len(texts("777")) == len(texts("888")) == 1 and "Big work of ravi" in texts("777")[0] and "Big work of kumar" in texts("888")[0]
        with workers.acting_for("kumar"):
            assert worker_day.handle_message(call, "888", "naalaiku leave")
            tomorrow = (datetime.now(workers.tz()).date() + timedelta(days=1))
            assert worker_day.is_leave(tomorrow)
        with workers.acting_for("ravi"):
            assert not worker_day.is_leave(tomorrow)
        calls.clear()
        morning = datetime.fromisoformat(f"{day}T09:30:00+05:30")
        send = lambda chat, text: call("sendMessage", chat_id=chat, text=text)
        workers.for_each(lambda: (reminders.send_due(send, morning), worker_day.send_summary(send, telegram_bot.worker_chat(), morning)))
        assert len(calls) == 4 and len(texts(customer[1:])) == 2
        assert "Work of ravi" in texts("777")[0] and "Work of kumar" in texts("888")[0] and "Work of ravi" not in texts("888")[0]

        # One worker with a problem does not stop the next
        done = []
        def act():
            done.append(workers.current_id())
            raise RuntimeError
        workers.for_each(act)
        assert done == ["ravi", "kumar"]

        # The invoice names the right worker, and the money goes to them
        paid_to = []
        with mock.patch.object(post_job.qrcode, "make", lambda url: paid_to.append(url) or mock.MagicMock()), \
                mock.patch.object(post_job.canvas.Canvas, "drawImage"), mock.patch.object(post_job.canvas.Canvas, "drawString") as drawn:
            for who in jobs:
                with workers.acting_for(who):
                    rec, _ = post_job.create_work_record(jobs[who], 250)
                    post_job.generate_pdf_invoice(rec)
        words = " ".join(str(c.args[2]) for c in drawn.call_args_list)
        assert "pa=ravi@bank" in paid_to[0] and "pa=kumar@bank" in paid_to[1] and "Kumar (Plumber)" in words and "kumar@bank" in words
        with workers.acting_for("kumar"):
            assert [r["job_id"] for r in post_job.load_records()] == [jobs["kumar"]]
    with workers.acting_for("kumar"):
        system, _ = context.ContextAssembler(workers.current(), knowledge.for_worker(workers.current())).build(CustomerMemory().load("+91"), "fan warranty tap")
    assert "Tap repair" in system and "warranty" not in system.lower() and "Ravi" not in system
    assert jobs["ravi"] and len(jobs) == 2


class _Everybody(_Bot):
    """The bot loop with several people. What is recorded is what really goes to Telegram, after routing.prepare()."""

    def __init__(self):
        super().__init__()
        self.answers = []  # of the AI model to sign-up questions

    def run(self, **update):
        self.calls, self.updates = [], [update]
        ai = mock.MagicMock()
        ai.Client.return_value.models.generate_content.side_effect = lambda **_: mock.Mock(text=self.answers.pop(0))
        with mock.patch.multiple(telegram_bot, _post=self.post, TOKEN="x", WORKER_CHAT_ID="777", SaatchiAgent=lambda *_: self.agent,
                                 genai=ai, transcribe_voice=lambda *_: self.voice), mock.patch.object(reminders, "run_forever"):
            try:
                telegram_bot.main()
            except KeyboardInterrupt:
                pass
        for _, _, p in self.calls:
            for row in json.loads(p.get("reply_markup") or "{}").get("inline_keyboard", []):
                assert all(len(b["callback_data"].encode()) <= 64 for b in row), row
        return [(chat, p["text"]) for method, chat, p in self.calls if method == "sendMessage"]

    def post(self, method, **p):
        return {"ok": True, "result": {"username": "test_bot"}} if method == "getMe" else self.call(method, **p)

    def data(self, chat, label) -> str:
        """The data of the newest button with this text in a chat."""
        return [b["callback_data"] for _, c, p in self.calls if c == str(chat) and p.get("reply_markup")
                for row in json.loads(p["reply_markup"])["inline_keyboard"] for b in row if label in b["text"]][-1]

    def press(self, chat, label):
        return self.tap(self.data(chat, label), chat)

    def join(self, user, name="Kumar Plumbing", services="Tap repair - 250\nPipe leak repair: Rs 400", country="India"):
        """Everything up to the summary."""
        self.say(user, "/join")
        self.press(user, "English")
        self.press(user, country)
        self.say(user, name)
        self.press(user, "Plumber")
        self.press(user, "Done")
        self.say(user, "Tambaram, Chromepet")
        self.press(user, "Prices")
        return self.say(user, services)


KUMAR_ID, LEKHA, MEENA = 88000001, 88000002, 99000001


def test_sign_up_answers():
    u = signup.understand
    assert u("hours", "7 AM to 5 PM") == ["07:00", "17:00"] and u("hours", "9.30am - 6pm") == ["09:30", "18:00"]
    assert u("hours", "6 PM to 9 AM") is u("hours", "kaalaila irundhu") is None
    assert u("days", "Mon, tuesday and Fri") == ["Mon", "Tue", "Fri"] and u("days", "Mon to Fri") is u("days", "not Sunday") is None
    assert u("services", "Tap repair 250, Pipe fitting - Rs. 1,200/-") == [{"label": "Tap repair", "price": 250}, {"label": "Pipe fitting", "price": 1200}]
    assert u("services", "tap repair\nDoor lock - <your price>\nGas refill 900") == [{"label": "Tap repair", "price": None}, {"label": "Door lock", "price": None}, {"label": "Gas refill", "price": 900}]
    assert u("trade", "plumber and Electrician") == ["Electrician", "Plumber"] and u("trade", "Plumber, Driver") is None
    both = signup.usual_services(["Plumber", "Painter"], [{"label": "Tap repair", "price": 250}, {"label": "Fan installation", "price": None}, {"label": "Tank cleaning", "price": None}])
    assert [s["label"] for s in both] == ["Tap repair", "Tank cleaning", "Pipe leak repair", "Toilet flush repair", "Room painting", "Door painting", "Wall patch work"]
    for bad in ("Tap repair 0", "Tap repair 250\nPipe", "250", "tap 1/2 inch 300", "குழாய் 250", "Tap 9999999"):
        assert u("services", bad) is None, bad
    assert u("name", "குமார்") is u("name", "x" * 50) is None and u("upi", "no bank") is None and u("trade", "Driver") is None
    for lang in language.ALL:  # every text exists and its places can be filled
        assert set(signup._T[lang]) == set(signup._T["english"]) and all(lang in signup._Q[s] for s in signup.STEPS)

    def ai(step, answer, text):
        return signup._ask_ai(lambda _: answer, step, "test", text)
    assert ai("name", '{"value": "Kumar"}', "குமார்") == "Kumar"
    assert ai("services", '{"value": [{"label": "Tap repair", "price": 250}]}', "tap repair irunoothi ambadhu rooba")
    assert ai("services", '{"value": [{"label": "Tap repair", "price": 300}]}', "tap repair 250 rooba") is None  # made up
    assert ai("services", '{"value": [{"label": "Tap repair", "price": null}]}', "tap repair fixed vilai illa") == [{"label": "Tap repair", "price": None}]
    assert ai("services", '{"value": [{"label": "Tap repair", "price": null}]}', "tap repair 250") is None  # the price was lost
    assert ai("trade", '{"value": ["Plumber", "Electrician"]}', "x") == ["Electrician", "Plumber"] and ai("trade", '{"value": ["driver", "Plumber"]}', "x") == ["Plumber", "Driver"] and ai("trade", '{"value": ["டிரைவர்"]}', "x") is None
    own = {"lang": "english", "trade": ["Painter", "Glass fitter"], "picking": ["Painter", "Glass fitter"]}
    taps = [b for row in signup._trade_rows(own) for b in row]
    assert ("✅ Glass fitter", f"join:trade:{len(signup.TRADES)}") in taps and ("Mason", "join:trade:5") in taps
    for bad in ("", "[]", '{"value": null}', '{"value": "x"}', '{"value": [{"price": -5}]}'):
        assert all(ai(step, bad, "text") is None for step in ("services", "hours", "trade")), bad


def _check_joining():
    storage.outside = None
    bot = _Everybody()
    role = bot.say(MEENA, "/start")
    assert "I am a worker" in str(bot.calls) and len(role) == 1

    # Kumar answers by button, text and voice. Nobody can write to him before the admin says yes
    assert "choose your language" in bot.say(KUMAR_ID, "/join")[0][1]
    assert "country" in bot.press(KUMAR_ID, "English")[0][1]
    assert "name" in bot.press(KUMAR_ID, "India")[0][1]
    bot.voice, bot.answers = "குமார் பிளம்பிங்", ['{"value": "Kumar Plumbing"}']
    assert "✅ Kumar Plumbing" in bot.say(KUMAR_ID)[0][1]
    done = bot.data(KUMAR_ID, "Done")
    bot.tap(done, KUMAR_ID)
    assert bot.note() == signup._T["english"]["pick"]
    bot.calls = [("x", str(KUMAR_ID), {"reply_markup": signup._rows(*signup._trade_rows(signup._get(KUMAR_ID)))})]
    for trade in ("Plumber", "Painter", "Electrician", "Painter"):  # the second tap takes it off again
        bot.press(KUMAR_ID, trade)
    assert bot.data(KUMAR_ID, "✅ Plumber") and "✅ Painter" not in str(bot.calls)
    assert "✅ Electrician, Plumber" in bot.tap(done, KUMAR_ID)[0][1]
    # Three answers are enough: the rest is usual, without any price
    shown = bot.say(KUMAR_ID, "Tambaram, Chromepet")[0][1]
    assert all(w in shown for w in ("Mon, Tue, Wed, Thu, Fri, Sat\n", "9:00 AM - 6:00 PM", "Tap repair: no fixed price", "Fan installation: no fixed price", "/prices")), shown
    bot.press(KUMAR_ID, "Work")
    bot.press(KUMAR_ID, "Electrician")
    assert "Fan installation" not in bot.press(KUMAR_ID, "Done")[0][1]
    bot.press(KUMAR_ID, "Days")
    bot.press(KUMAR_ID, "Every day")
    bot.press(KUMAR_ID, "Hours")
    bot.press(KUMAR_ID, "8:00 AM")
    asked = bot.press(KUMAR_ID, "Prices")[0][1]
    assert "Tap repair - <your price>" in asked and not re.search(r"\d{2,}", asked.split("\n\n", 1)[1])  # no price is suggested
    bot.say(KUMAR_ID, "Tap repair - 250\nPipe leak repair: Rs 400")
    bot.press(KUMAR_ID, "UPI ID")
    assert "could not understand" in bot.say(KUMAR_ID, "my upi")[0][1]
    done = bot.say(KUMAR_ID, "kumar@okaxis")[0][1]
    assert all(w in done for w in ("Kumar Plumbing", "Plumber", "Tambaram", "8:00 AM - 8:00 PM", "Tap repair: Rs. 250", "kumar@okaxis", "2000")), done
    assert not storage.all_docs("workers")
    first = bot.data(KUMAR_ID, "All correct")
    bot.press(KUMAR_ID, "Area")
    bot.say(KUMAR_ID, "Tambaram")
    newest = bot.data(KUMAR_ID, "All correct")
    assert not any(c == "777" for c, _ in bot.tap(first, KUMAR_ID))  # the button of the old summary
    sent = bot.tap(newest, KUMAR_ID)
    assert [c for c, _ in sent] == [str(KUMAR_ID), "777"] and "PUDHU WORKER" in sent[1][1] and not storage.all_docs("workers")
    yes, no = bot.data(777, "Serthuko"), bot.data(777, "Vendaam")
    assert bot.say(MEENA, "/start w_kumar")[0][1] == signup.NO_LINK
    for data in (yes, no):  # only the admin, and not from another chat
        bot.tap(data, KUMAR_ID); bot.tap(data, KUMAR_ID, 777); bot.tap(data, 777, KUMAR_ID)
    assert not storage.all_docs("workers")
    welcome = bot.tap(yes)
    assert welcome[0][0] == str(KUMAR_ID) and "https://t.me/test_bot?start=w_kumar" in welcome[0][1]
    bot.tap(yes); bot.tap(no)
    assert [(w["id"], w["active"], w["chat_id"]) for w in storage.all_docs("workers")] == [("kumar", True, str(KUMAR_ID))]
    with workers.acting_for("kumar"):
        system, _ = context.ContextAssembler(workers.current(), knowledge.for_worker(workers.current())).build(CustomerMemory().load("+91"), "tap repair price")
        assert "Rs 250 labour" in system and not re.search(r"Ravi|[Ff]an\b|30-day", system), system
        assert "switch" not in approvals.customer_text({"kind": "emergency", "summary": "x"}, "yes", "Kumar", "english").lower()
        assert workers.upi_id() == "kumar@okaxis" and workers.current()["rate_card"]["tap_repair"]["price"] == 250

    # Meena opens his link: her message goes to him, not to Ravi. His answer reaches her
    assert "Kumar Plumbing" in bot.say(MEENA, "/start w_kumar")[0][1]
    assert bot.data(MEENA, "English") == "kumar~lang:english"
    bot.press(MEENA, "English")
    sent = bot.say(MEENA, "My tap is broken, please help me")
    assert [c for c, _ in sent] == [str(KUMAR_ID), str(MEENA)] and "passed your message to Kumar Plumbing" in sent[1][1], sent
    reply = bot.data(KUMAR_ID, "Reply")
    assert reply.startswith("kumar~reply:")
    with workers.acting_for("ravi"):
        assert storage.get("customers", f"+{MEENA}") is None

    # Kumar is also a customer of Ravi. What he does as a worker still works, and he always sees who he is
    assert "Ravi Kumar" in bot.say(KUMAR_ID, "/start w_ravi")[0][1] and bot.calls[-1][2]["text"].startswith("👤 Customer ➜ Ravi Kumar")
    sent = bot.say(KUMAR_ID, "My fan is broken, please help me")
    assert sent[0][0] == "777" and sent[1][1].startswith("👤 Customer ➜ Ravi Kumar")
    assert "Only" not in str(sent) and bot.say(KUMAR_ID, "/summary")[0][1].startswith("🛠 Kumar Plumbing")
    sent = bot.say(MEENA, "Are you coming today? Please tell me")
    assert sent[0][0] == str(KUMAR_ID) and sent[0][1].startswith("🛠 Kumar Plumbing")
    bot.tap(reply, KUMAR_ID)
    shown = bot.say(KUMAR_ID, "I come at 5")
    assert [c for c, _ in shown] == [str(KUMAR_ID)] and "I come at 5" in shown[0][1]
    assert (str(MEENA), "💬 Message from Kumar Plumbing:\n\nI come at 5") in bot.press(KUMAR_ID, "Send")
    assert "worker account" in bot.say(KUMAR_ID, "hello there")[0][1]  # a worker's small talk is no customer request
    assert "leave" in bot.say(KUMAR_ID, "naalaiku leave")[0][1]
    for who, name in ((MEENA, "Kumar Plumbing"), (55500501, "Ravi Kumar")):  # customers are refused, with the right name
        refused = bot.say(who, "/summary")
        assert len(refused) == 1 and name in refused[0][1] and "SUMMARY" not in refused[0][1]

    # Meena now writes to Ravi. CONFIRM, PAID and a clear rating still go to Kumar, who asked for them
    with workers.acting_for("kumar"):
        storage.add("calendar", {"id": "JOB-K", "phone": f"+{MEENA}", "service": "Tap repair", "address": "1 Main Road, Tambaram", "status": "booked",
                                 "date": "2026-12-30", "start": "2026-12-30T10:00:00+05:30", "end": "2026-12-30T11:00:00+05:30"})
        record = storage.get("customers", f"+{MEENA}")
        bookings.sync_jobs(record)
        storage.update("customers", record)
    bot.say(MEENA, "/start w_ravi")
    sent = dict(bot.say(KUMAR_ID, "/done JOB-K 250 tap changed"))
    assert sent[str(MEENA)].startswith("👤 Customer ➜ Kumar Plumbing") and bot.data(MEENA, "💬") == "kumar~talk"
    with mock.patch.object(telegram_bot, "send_pdf") as pdf:
        assert "kumar@okaxis" in bot.say(MEENA, "CONFIRM")[0][1] and pdf.called
    assert any(c == str(KUMAR_ID) and "PAID JOB-K" in t for c, t in bot.say(MEENA, "PAID"))
    bot.say(KUMAR_ID, "PAID JOB-K")
    bot.say(MEENA, "2")  # may answer a question of Ravi's assistant
    with workers.acting_for("kumar"):
        assert storage.get("work_records", "JOB-K")["rating"] is None
    bot.say(MEENA, "5 Super work")
    with workers.acting_for("kumar"):
        assert storage.get("work_records", "JOB-K")["rating"] == 5
    with workers.acting_for("ravi"):
        assert not [r for r in post_job.load_records() if r["job_id"] == "JOB-K"]

    # A change by Kumar counts at once and the admin hears it. A second Kumar gets another link
    assert "Tap repair - 250" in bot.say(KUMAR_ID, "/prices")[0][1]
    bot.say(KUMAR_ID, "Tap repair 300")
    assert any(c == "777" and "MAATHIRUKKAANGA" in t and "Rs. 300" in t for c, t in bot.press(KUMAR_ID, "save"))
    with workers.acting_for("kumar"):
        assert list(workers.current()["rate_card"]) == ["tap_repair"] and workers.current()["rate_card"]["tap_repair"]["price"] == 300
    bot.join(LEKHA, "Kumar Water Works")
    bot.press(LEKHA, "All correct")
    assert "w_kumar2" in bot.press(777, "Serthuko")[0][1]

    # The admin can stop a worker: then nobody reaches them, also with an old button. And only the admin sees the list
    assert "kumar2" not in str(bot.say(KUMAR_ID, "/workers"))
    assert "kumar2" in bot.say(777, "/workers")[0][1]
    pause = bot.data(777, "Niruthu: kumar")
    bot.tap("admin:pause:kumar")
    assert bot.say(MEENA, "/start w_kumar")[0][1] == signup.NO_LINK
    assert bot.tap("kumar~talk", MEENA) == [] and "kumar" in pause
    assert workers.active_ids() == ["ravi", "kumar2"]
    assert "sample worker" in bot.say(777, "/join")[0][1]


def test_joining_through_the_bot_loop():
    _reset_data()
    try:
        _check_joining()
    finally:
        storage.outside = workers.RAVI


def test_workers_keep_their_data_apart():
    _reset_data()
    try:
        _check_workers()
    finally:
        storage.outside = workers.RAVI


class _WhatsApp(_Site):
    """The server with WhatsApp switched on. Meta is made up: nothing is really sent."""

    SETTINGS = {"WHATSAPP_TOKEN": "t", "WHATSAPP_PHONE_NUMBER_ID": "111", "WHATSAPP_APP_SECRET": "secret", "WHATSAPP_VERIFY_TOKEN": "verify",
                "WHATSAPP_TEMPLATE": "", "WHATSAPP_NUMBER": ""}

    def __enter__(self):
        from fastapi.testclient import TestClient
        self.out, self.n, self.down = [], 0, False
        self.patches = [mock.patch.multiple(config, **self.SETTINGS), mock.patch.object(whatsapp, "_api", self.api), mock.patch.dict(channels.senders),
                        mock.patch.object(whatsapp, "_per_minute", limits.Window(1000, 60)),
                        mock.patch.object(telegram_bot, "transcribe", lambda client, audio, mime: f"{audio.decode()} {mime}")]
        [p.start() for p in self.patches]
        self.agent.pass_to_worker = telegram_bot.pass_to_worker  # as main.py does
        whatsapp.add_to(self.app, self.agent)
        self.http = TestClient(self.app, base_url="https://saatchi.test")
        return super().__enter__()

    def __exit__(self, *_):
        super().__exit__()
        [p.stop() for p in reversed(self.patches)]

    def api(self, url, data=None, content_type=""):
        if self.down:
            raise urllib.error.HTTPError("", 400, "", None, None)
        if url.endswith("/111/messages"):
            self.out.append(json.loads(data))
            return b"{}"
        if url.endswith("/111/media"):
            assert b"%PDF" in data and "boundary=" in content_type
            return b'{"id": "media1"}'
        return b'{"url": "https://media", "mime_type": "audio/ogg; codecs=opus"}' if url.endswith("/voice1") else b"spoken words"

    def post(self, value, secret="secret", field="messages", number="111"):
        import hashlib
        import hmac
        body = json.dumps({"object": "whatsapp_business_account", "entry": [{"changes": [{"field": field, "value": {
            "metadata": {"phone_number_id": number}, **value}}]}]}).encode()
        sign = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return self.http.post("/webhook/whatsapp", content=body, headers={"X-Hub-Signature-256": sign}).status_code

    def message(self, phone="919876543210", user_id="IN.1", text=None, at=None, **more):
        self.n += 1
        return {"contacts": [{"profile": {"name": "Meena", "username": "meena"}, "user_id": user_id}], "messages": [{
            **({"from": phone} if phone else {}), "from_user_id": user_id, "id": f"wamid.{self.n}", "timestamp": str(int((at or datetime.now()).timestamp())),
            **({"type": "text", "text": {"body": text}} if text else more)}]}

    def say(self, text=None, **more) -> list:
        """Returns what Meta was asked to send."""
        self.out = []
        assert self.post(self.message(text=text, **more)) == 200
        return self.out

    def choices(self) -> dict:
        action = self.out[-1]["interactive"]["action"]
        if "buttons" in action:
            return {b["reply"]["title"]: b["reply"]["id"] for b in action["buttons"]}
        return {r["title"]: r["id"] for r in action["sections"][0]["rows"]}

    def tap(self, data, **more):
        return self.say(type="interactive", interactive={"type": "button_reply", "button_reply": {"id": data, "title": "x"}}, **more)


def _wa_text(message) -> str:
    return (message.get("text") or message["interactive"]["body"])["body" if message["type"] == "text" else "text"]


def test_whatsapp_webhook():
    with _WhatsApp() as wa:
        ask = {"hub.mode": "subscribe", "hub.verify_token": "verify", "hub.challenge": "123"}
        assert wa.http.get("/webhook/whatsapp", params=ask).text == "123"
        assert wa.http.get("/webhook/whatsapp", params={**ask, "hub.verify_token": "x"}).status_code == 403
        # Only Meta, only messages, only our number
        assert wa.post(wa.message(text="hi"), secret="other") == 403 and not wa.out
        assert wa.post(wa.message(text="hi"), number="222") == wa.post(wa.message(text="hi"), field="calls") == 200 and not wa.out
        # A message that comes again is answered once. An old one, from while the server was down, is not
        again = wa.message(text="hi")
        assert wa.post(again) == wa.post(again) == 200 and len(wa.out) == 1
        assert not wa.say("hi", at=datetime.now() - timedelta(days=2))
        assert not wa.say(type="reaction", reaction={"emoji": "x"})
        assert wa.post({"statuses": [{"status": "failed", "errors": [{"code": 131047}]}]}) == 200
        health = wa.http.get("/health/whatsapp").json()
        assert health["ready"] and health["last_error"]["code"] == 131047 and "secret" not in str(health)
        assert "Gemini" in wa.http.get("/privacy").text
    with mock.patch.dict(channels.senders), _Site() as site, mock.patch.multiple(config, **dict.fromkeys(_WhatsApp.SETTINGS, "")):
        from fastapi.testclient import TestClient
        whatsapp.add_to(site.app, site.agent)  # not set up
        http = TestClient(site.app, base_url="https://saatchi.test")
        assert http.post("/webhook/whatsapp", content=b"{}").status_code == 503 and "whatsapp" not in channels.senders
        assert http.get("/webhook/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": ""}).status_code == 403


def test_whatsapp_customers():
    """One number for all workers: the link says whose customer somebody is, and nobody is Ravi's by accident."""
    with _WhatsApp() as wa:
        storage.add("workers", {**workers.profile("ravi"), "id": "kumar", "name": "Kumar", "business": "Kumar Plumbing", "trade": "Plumber",
                                "active": True, "chat_id": "888", "upi_id": "", "knowledge": "Plumber"})
        storage.outside = None  # as on the real server
        try:
            me = "whatsapp:+919876543210"
            assert "open the link" in _wa_text(wa.say("Fan repair venum")[0]) and not wa.model.called
            wa.tap(wa.choices()["Try the sample"])
            assert "Ravi Kumar" in _wa_text(wa.out[0]) and routing.of_message(me, "777") == "ravi"
            assert list(wa.choices()) == ["English", "தமிழ்", "Tanglish", "हिन्दी"]  # four, so a list and not buttons
            assert "link does not work" in _wa_text(wa.say("Hi w_nobody")[0]) and routing.of_message(me, "777") == "ravi"

            wa.say("Hi w_kumar")
            assert "Kumar's assistant" in _wa_text(wa.out[0])
            english = wa.choices()["English"]
            assert english == "kumar~lang:english" and "in English" in _wa_text(wa.tap(english)[0])
            assert _wa_text(wa.say("Tap leaking")[0]) == "Hello there"
            assert "98765" not in str(wa.model.call_args)  # the AI model does not get the number
            wa.model.side_effect = TimeoutError()
            wa.say("Can you come?")
            to, alert = wa.sent[-1]
            assert to == "888" and "Meena (+91 98765 43210)" in alert and "Can you come?" in alert
            with workers.acting_for("kumar"):
                assert storage.get("customers", me)["language"] == "english" and len(storage.get("customers", me)["turns"]) == 4
            with workers.acting_for("ravi"):
                assert storage.get("customers", me) is None

            # The number is hidden later: the same customer. Somebody who never showed one is reached by the user ID
            wa.say("Still there?", phone=None)
            with workers.acting_for("kumar"):
                assert len(storage.get("customers", me)["turns"]) == 6
            assert wa.out[0]["to"] == "919876543210"
            assert wa.say("Hi w_kumar", phone=None, user_id="IN.2")[0]["recipient"] == "IN.2"
            wa.say("Hello", phone=None, user_id="IN.2")
            assert "Meena (@meena)" in wa.sent[-1][1]
            # A number without + that looks Indian, from Singapore
            assert wa.say("hi", phone="6591234567", user_id="SG.1")[0]["to"] == "6591234567"

            # The worker is switched off
            storage.change_if("workers", "kumar", {}, {"active": False})
            assert "not taking messages" in _wa_text(wa.say("Hello")[0])
            with mock.patch.object(config, "WHATSAPP_NUMBER", "+91 90000 00000"):
                assert signup._links(lambda *_: {"result": {"username": "b"}}, "kumar").endswith("https://wa.me/919000000000?text=Hi%20w_kumar")
            assert "wa.me" not in signup._links(lambda *_: {"result": {"username": "b"}}, "kumar")
        finally:
            storage.outside = workers.RAVI


def test_whatsapp_messages():
    """Booking, voice, the finished job and the 24 hours."""
    me = "whatsapp:+919876543210"
    with _WhatsApp() as wa:
        wa.say("Hi w_ravi")
        wa.tap("lang:english")
        function = mock.Mock(args={"date": wa.day, "start_time": "10:00 AM", "service": "Fan install", "address": "12 Gandhi Street, Adyar", "items": ONE_FAN})
        function.name = "book_job"
        content = agent_module.types.Content(role="model", parts=[agent_module.types.Part(text="x")])
        booking = mock.Mock(function_calls=[function], candidates=[mock.Mock(content=content)], text="")
        storage.change_if("customers", me, {}, {"turns": [PRICE_SHOWN]})
        wa.model.side_effect = lambda **_: booking
        confirmed = _wa_text(wa.say("Yes, book it")[0])
        alert, = wa.to_worker("NEW JOB")
        assert "confirmed" in confirmed and "Phone: +91 98765 43210 (WhatsApp)" in alert, (confirmed, alert)
        job = bookings.upcoming(me)[0]["id"]

        # Buttons: the same address as last time
        function.args = {**function.args, "start_time": "3:00 PM", "service": "Switch", "items": [{"service_key": "switch_socket", "quantity": 1}]}
        wa.say("And a switch")
        for _ in range(3):  # price, address: whatever is asked, by buttons or "yes"
            if len(bookings.upcoming(me)) == 2:
                break
            wa.tap(wa.choices()["Same address"]) if wa.out[-1]["type"] == "interactive" else wa.say("Yes")
        assert len(bookings.upcoming(me)) == 2, wa.out

        wa.model.side_effect = lambda **p: mock.Mock(function_calls=[], text="Heard: " + p["contents"][-1].parts[0].text)
        assert _wa_text(wa.say(type="audio", audio={"id": "voice1"})[0]) == "Heard: spoken words audio/ogg"
        with mock.patch.object(telegram_bot, "transcribe", side_effect=TimeoutError()):
            assert "passed your message" in _wa_text(wa.say(type="audio", audio={"id": "voice1"})[0]) and "voice note" in wa.sent[-1][1]
        assert "only text and voice" in _wa_text(wa.say(type="image", image={"id": "i"})[0])
        assert "only Ravi Kumar" in _wa_text(wa.say("/summary")[0])

        # Done, CONFIRM with the invoice, PAID
        wa.out = []
        assert telegram_bot.handle_command("777", "777", f"/done {job} 700 ok", "Ravi Kumar") and "CONFIRM" in _wa_text(wa.out[0])
        pdf, text = wa.say("CONFIRM")
        assert pdf["document"] == {"id": "media1", "filename": f"INV-{job}.pdf"} and "700" in _wa_text(text)
        assert "told Ravi Kumar" in _wa_text(wa.say("PAID")[0]) and wa.to_worker(f"PAID {job}")
        wa.out = []
        telegram_bot.handle_command("777", "777", f"PAID {job}", "Ravi Kumar")
        assert "rating" in _wa_text(wa.out[0]) and "5/5" in _wa_text(wa.say("5 Super work")[0])

        # More than 24 hours later: only with a template, and the worker is told when that is missing
        old = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
        storage.change_if("people", me, {}, {"wrote_at": old})
        wa.out = []
        bot = _Bot()
        for template in ("", "booking_update"):
            with mock.patch.object(config, "WHATSAPP_TEMPLATE", template):
                with mock.patch.multiple(telegram_bot, call=bot.call, TOKEN="x", WORKER_CHAT_ID="777"):
                    bot.calls = []
                    telegram_bot.pass_to_worker("Meena", "", "hi", me)
                bot.tap(bot.buttons()["💬 Reply"])
                bot.say(777, "I will\ncome")
                bot.tap(bot.buttons()["✅ Anuppu"])
                edited = [p["text"] for m, _, p in bot.calls if m == "editMessageText"][0]
                assert ("24 mani" in edited and not wa.out) if not template else "✅ Anuppiten" in edited, edited
        sent, = wa.out
        words = [p["text"] for p in sent["template"]["components"][0]["parameters"]]
        assert sent["template"]["name"] == "booking_update" and words[0] == "Ravi Kumar" and words[1].endswith("I will come")

        # Long choices do not fit on buttons
        storage.change_if("people", me, {}, {"wrote_at": datetime.now(timezone.utc).isoformat()})
        wa.out = []
        whatsapp.send(me, "**Hi**", json.dumps({"inline_keyboard": [[{"text": "A title with more than 24 letters", "callback_data": "x"}]]}))
        row, = wa.out[0]["interactive"]["action"]["sections"][0]["rows"]
        assert row == {"id": "x", "title": "A title with more than 2", "description": "A title with more than 24 letters"} and _wa_text(wa.out[0]) == "*Hi*"


def test_workers_every_entrance_says_whose_data():
    """As on the real server, where nothing works outside acting_for(): the bot, the website and the reminders."""
    _reset_data()
    site, bot = _Site(), _Bot()
    storage.outside = None
    try:
        with site:
            a = site.browser()
            assert all(a.http.get(path).status_code == 200 for path in ("/", "/ravi", "/chat", "/chat/state"))
            assert a.http.get("/chat/slots", params={"service": "fan_install"}).json()["slots"]
            a.book(site.day, "10:00")
            assert "confirmed" in a.contact() and len(site.to_worker("NEW JOB")) == 1  # sent after the answer, in the background
            a.say("Do you also do AC?")
        sent = bot.say(55500501, "Fan repair venum")
        assert [chat for chat, _ in sent] == ["777", "55500501"] and "chinna problem" not in sent[1][1], sent
        answers = bot.say(777, "/testjob JOB-OLD001")
        assert any("JOB-OLD001 test job" in text for _, text in answers), answers
        stop = mock.Mock(side_effect=KeyboardInterrupt)
        seen = []
        with mock.patch.object(reminders, "_check_one", lambda send, chat: seen.append(chat())), mock.patch.object(reminders.time, "sleep", stop):
            try:
                reminders.run_forever(None, lambda: workers.current_id())
            except KeyboardInterrupt:
                pass
        assert seen == ["ravi"]
    finally:
        storage.outside = workers.RAVI


def _add_kumar():
    storage.add("workers", {**workers.profile("ravi"), "id": "kumar", "name": "Kumar", "business": "Kumar Plumbing", "trade": "Plumber",
                            "active": True, "chat_id": "888", "upi_id": "", "knowledge": "Plumber"})


def test_consent_in_the_chats():
    """Before YES nothing is saved and the AI model gets nothing, neither text nor voice. After it the same message is answered."""
    _reset_data()
    _add_kumar()
    storage.outside = None

    def customers(worker_id):
        with workers.acting_for(worker_id):
            return [c for c in storage.all_docs("customers") if c["turns"] or c.get("consent")]
    try:
        bot = _Everybody()
        bot.agent.client.models.generate_content = mock.Mock(side_effect=lambda **_: mock.Mock(function_calls=[], text="Fan is Rs. 350"))
        model = bot.agent.client.models.generate_content
        with mock.patch.object(consent, "needed", _consent_needed):
            asked = bot.say(MEENA, "How much for a fan please?")
            assert len(asked) == 1 and "Gemini" in asked[0][1] and "Nobody comes" in asked[0][1] and "/privacy" in asked[0][1]
            assert not model.called and not customers("ravi")
            assert "saved nothing" in bot.press(MEENA, "No")[0][1]
            assert not customers("ravi") and not consent._held
            bot.say(MEENA, "How much for a fan please?")
            assert (str(MEENA), "Fan is Rs. 350") in bot.press(MEENA, "Yes, OK") and customers("ravi")[0]["consent"]["version"] == 1
            assert bot.say(MEENA, "And two fans?") == [(str(MEENA), "Fan is Rs. 350")]  # asked once

            # Another worker gets an own question, without the words about the sample
            bot.say(MEENA, "/start w_kumar")
            bot.press(MEENA, "English")
            with mock.patch.object(bot, "voice", "Tap leaking here please"):
                asked = bot.say(MEENA)
                assert "Kumar sees them" in asked[0][1] and "Nobody comes" not in asked[0][1] and not customers("kumar")
                assert (str(MEENA), "Fan is Rs. 350") in bot.press(MEENA, "Yes, OK")
            assert customers("kumar")[0]["turns"][0]["text"] == "Tap leaking here please"
            # After a restart the held message is gone: they are asked for it
            bot.say(LEKHA, "Fan repair venum")
            consent._held.clear()
            assert "innoru thadava" in bot.press(LEKHA, "Aama")[0][1]
            # The worker's own account and answers about a finished job are never held up
            assert "Gemini" not in str(bot.say(777, "/summary"))
    finally:
        storage.outside = workers.RAVI
        consent._held.clear()

    with _WhatsApp() as wa, mock.patch.object(consent, "needed", _consent_needed):
        wa.say("Hi w_ravi")
        wa.tap(wa.choices()["English"])
        me = "whatsapp:+919876543210"
        assert "Is that OK?" in _wa_text(wa.say("Fan repair")[0]) and not wa.model.called and not storage.get("customers", me)["turns"]
        assert "Is that OK?" in _wa_text(wa.say(type="audio", audio={"id": "voice1"})[0]) and not wa.model.called
        assert [_wa_text(m) for m in wa.tap("consent:yes")] == ["Hello there"] * 2
        assert "spoken words" in storage.get("customers", me)["turns"][2]["text"] and len(wa.say("More")) == 1


def test_consent_on_the_website():
    with _Site() as site:
        a = site.browser()
        for path, body in (("message", {"text": "hi"}), ("contact", {"name": "Meena", "phone": "9876543210"}), ("language", {})):
            assert a.post(path, 428, agreed=False, **body)["detail"] == "consent"
        a.book(site.day, "10:00", 428, agreed=False)
        assert not any(storage.all_docs(n) for n in ("web_chats", "customers", "calendar")) and not a.http.cookies
        assert a.say("hi") == "Hello there" and web_chat.get(a.id)["consent"]["version"] == 1
        assert a.say("again", agreed=False) == "Hello there"
        page = a.http.get("/chat?lang=tamil").text
        assert "Gemini" in page and "/deletemydata" in page


def test_bot_goes_on_after_an_error():
    """Somebody blocked the bot, so nothing can be sent to them. The next customer is still answered."""
    _reset_data()
    bot = _Bot()
    bot.errors["555"] = urllib.error.HTTPError("", 403, "", None, None)
    with mock.patch.object(telegram_bot, "voice_not_heard", side_effect=RuntimeError()), mock.patch.object(telegram_bot, "voice_needs_consent", side_effect=OSError()):
        bot.say(555)
    later = {"message": {"message_id": 6, "chat": {"id": 556}, "from": {"id": 556}, "text": "/language"}}
    with mock.patch.object(telegram_bot, "handle_update", side_effect=[RuntimeError(), None]) as handled:
        bot.calls, bot.updates = [], [later, later]
        with mock.patch.multiple(telegram_bot, call=bot.call, TOKEN="x", WORKER_CHAT_ID="777", SaatchiAgent=lambda *_: bot.agent, genai=mock.MagicMock()), \
                mock.patch.object(reminders, "run_forever"):
            try:
                telegram_bot.main()
            except KeyboardInterrupt:
                pass
        assert handled.call_count == 2


def test_alerts():
    _reset_data()
    told = []
    with mock.patch.multiple(alerts, send=told.append, _seen={}, _told={}, _failures=alerts.defaultdict(alerts.deque)):
        assert not alerts.health()["ok"]
        alerts.beat(alerts.TELEGRAM); alerts.beat(alerts.REMINDERS)
        assert alerts.health() == {"ok": True, "telegram": True, "reminders": True, "database": True}
        alerts.check()
        assert not told and storage.get("system", "heartbeat")["at"]
        alerts.ai_failed(429); alerts.ai_failed(429)
        assert not told
        for _ in range(5):
            alerts.ai_failed(429)
        assert len(told) == 1 and "limit" in told[0]
        alerts._seen[alerts.TELEGRAM] -= 400
        alerts.check(); alerts.check()
        assert len(told) == 2 and "Telegram bot" in told[1]
        with mock.patch.object(storage, "status", return_value={"connected": False, "error": "X"}):
            alerts.check()
        assert "MongoDB Atlas" in told[2]
        # A problem that could not be told is told later
        with mock.patch.object(alerts, "send", mock.Mock(side_effect=OSError())):
            alerts.problem("new", "x")
        alerts.problem("new", "x")
        assert len(told) == 4
        alerts.tell_if_it_was_down()
        assert len(told) == 4
        storage.change_if("system", "heartbeat", {}, {"at": (datetime.now(workers.tz()) - timedelta(hours=3)).isoformat()})
        alerts.tell_if_it_was_down()
        assert "velai seiyala" in told[4]


def _finished(job_id, customer, days_ago, **more):
    at = (datetime.now(workers.tz()) - timedelta(days=days_ago)).strftime("%Y-%m-%d 12:00")
    storage.add("work_records", {"job_id": job_id, "customer_chat_id": customer, "customer_name": "Meena", "service": "Fan", "address": "12 Main Road", "amount": 700,
                                 "notes": "at Meena's", "status": "verified", "completed_at": at, "verified_at": at, "paid": False, "rating": None, "review": None, **more})


def test_payment_reminders():
    _reset_data()
    sent = []
    send = lambda chat, text: sent.append((chat, text))
    noon = datetime.now(workers.tz()).replace(hour=12, minute=30)
    for job_id, days, more in (("JOB-TODAY", 0, {}), ("JOB-ONE", 1, {}), ("JOB-THREE", 4, {}), ("JOB-OLD", 9, {}), ("JOB-SAID", 1, {"customer_says_paid": True}),
                               ("JOB-TEST", 1, {"test": True}), ("JOB-PAID", 1, {"paid": True}), ("JOB-ASKED", 1, {"status": "awaiting_confirmation"})):
        _finished(job_id, "555", days, **more)
    assert payments.send_due(send, noon.replace(hour=7)) == 0
    assert payments.send_due(send, noon) == 2 and payments.send_due(send, noon) == 0
    assert {c for c, _ in sent} == {"555"} and all("₹700" in t and "PAID" in t for _, t in sent) and "JOB-ONE" in sent[0][1]
    assert payments.send_due(send, noon + timedelta(days=1)) == 1  # only today's job, now a day old
    with mock.patch.object(config, "UPI_ID", "ravi@bank"):
        assert payments.send_due(send, noon + timedelta(days=2)) == 1 and "UPI ID: ravi@bank" in sent[-1][1] and "JOB-ONE" in sent[-1][1]  # the second one
    assert payments.send_due(mock.Mock(side_effect=OSError()), noon + timedelta(days=3)) == 0
    assert payments.send_due(send, noon + timedelta(days=3)) == 1


def _check_cleanup():
    """The admin's list, one customer, and the whole sample worker. On whichever storage is in use."""
    storage.outside = None
    _add_kumar()
    day = _future_day(workers.profile("ravi"), 9).isoformat()
    for worker_id in ("ravi", "kumar"):
        with workers.acting_for(worker_id):
            for phone, name in (("+555", "Meena"), ("+556", "Lekha")):
                storage.add("customers", {**CustomerMemory().load(phone), "name": name})
                _finished(f"JOB-{name}-{worker_id}", phone[1:], 1, rating=5, review="Meena says good")
            booked = calendar_tool.book(workers.profile("ravi"), "+555", day, "10:00", 1, "Fan", "12 Main Road", "")["job_id"]
    routing.become_customer("555", "kumar")
    bot, copies = _Everybody(), []
    backup_works = mock.Mock(side_effect=lambda: copies.append(1) or True)
    forget = f"/forget_{cleanup.code('kumar', '+555')}"

    def records(worker_id):
        with workers.acting_for(worker_id):
            return {r["job_id"]: r for r in storage.all_docs("work_records")}
    with mock.patch.object(cleanup, "send_backup", backup_works):
        listed = bot.say(777, "/customers")[0][1]
        assert forget in listed and "/forget_sample" in listed and "Kumar Plumbing: 2 customers" in listed
        for somebody in (888, 555):
            assert "forget_" not in str(bot.say(somebody, "/customers"))
            bot.say(somebody, forget)
            bot.tap(forget.replace("/forget_", "forget:"), somebody)
            assert bot.note() == "Admin mattum dhaan."
        bot.say(777, "/forget_0000000000")
        assert "list-la illa" in bot.calls[-1][2]["text"]
        assert booked in bot.say(777, forget)[0][1] and "reply_markup" not in bot.calls[-1][2]  # a job to come
        with workers.acting_for("kumar"):
            storage.change_if("calendar", booked, {}, {"status": "cancelled"})
        bot.say(777, forget)
        backup_works.side_effect = OSError()
        bot.press(777, "azhi")
        with workers.acting_for("kumar"):
            assert storage.get("customers", "+555")  # no backup, nothing deleted
        backup_works.side_effect = lambda: copies.append(1) or True
        bot.say(777, forget)
        bot.press(777, "azhi")
        assert copies == [1]
        with workers.acting_for("kumar"):
            assert [c["_id"] for c in storage.all_docs("customers")] == ["+556"] and not storage.all_docs("calendar")
            assert post_job.get_profile_stats()["verified_count"] == 2 and post_job.get_profile_stats()["avg_rating"] == 5
        mine = records("kumar")["JOB-Meena-kumar"]
        assert mine["amount"] == 700 and not any(w in str({k: v for k, v in mine.items() if k != "job_id"}) for w in ("Meena", "555", "Main Road"))
        assert storage.get("people", "555") is None and len(records("ravi")) >= 2
        bot.say(777, "/forget_sample")
        bot.press(777, "azhi")
        with workers.acting_for("ravi"):
            assert not any(storage.all_docs(n) for n in storage.COLLECTIONS if n not in storage.GLOBAL)
        assert len(records("kumar")) == 2 and workers.active_ids() == ["ravi", "kumar"]

        # A customer asks for it: the admin gets the command. They hear "passed on" only when that is true
        told = []
        with mock.patch.object(alerts, "send", told.append):
            assert "delete aagum" in bot.say(556, "/deletemydata")[0][1] and cleanup.code("ravi", "+556") in told[0]
        assert "velai seiyala" in bot.say(556, "/deletemydata")[0][1]


def test_cleanup():
    _reset_data()
    try:
        _check_cleanup()
    finally:
        storage.outside = workers.RAVI


def _check_backup(db):
    """Sent once a day, and everything comes back exactly as it was."""
    files, at = [], datetime.now(workers.tz()).replace(hour=21, minute=5)

    def send(chat, name, content, mime, caption):
        files.append(content)
        assert chat == "777" and name.endswith(".json.gz")
        return {"ok": True}
    with mock.patch.object(backup, "_last_try", float("-inf")), mock.patch.object(alerts, "send", mock.Mock()) as told:
        assert not backup.send_due(mock.Mock(side_effect=OSError()), "777", at) and told.called
        assert not backup.send_due(send, "777", at)  # not again at once
        backup._last_try = float("-inf")
        assert backup.send_due(send, "777", at) and not backup.send_due(send, "777", at)
        assert not backup.send_due(send, "777", at + timedelta(hours=20)) and backup.send_due(send, "777", at + timedelta(days=1))
        try:
            backup.send_now(send, "-100")
            raise AssertionError("sent to a group")
        except RuntimeError:
            pass
    before = storage.snapshot()
    assert before["customers"] and before["calendar"]
    gone = before["customers"][0]
    db["customers"].delete_one({"_id": gone["_id"]})
    db["calendar"].delete_many({})
    changed = before["work_records"][0]["_id"]
    db["work_records"].update_one({"_id": changed}, {"$set": {"amount": 1}})
    assert restore_backup.restore(files[-1], db, write=False)["customers"][1] == 1 and not db["calendar"].count_documents({})
    restore_backup.restore(files[-1], db, write=True)
    after = storage.snapshot()
    by_id = lambda docs: {d["_id"]: d for d in docs}
    assert by_id(after["customers"]) == by_id(before["customers"]) and by_id(after["calendar"]) == by_id(before["calendar"])
    assert db["work_records"].find_one({"_id": changed})["amount"] == 1  # what is there is never changed


def test_storage_json():
    _reset_data()
    _check_storage()


def test_storage_mongodb():
    uri = os.getenv("TEST_MONGODB_URI")
    if not uri:
        print("MongoDB check skipped (TEST_MONGODB_URI is not set)")
        return
    from pymongo import MongoClient
    MongoClient(uri).drop_database("saatchi_test")
    _reset_data()
    config.MONGODB_URI, storage.DB_NAME = uri, "saatchi_test"
    try:
        _check_storage()
        _check_backup(MongoClient(uri)["saatchi_test"])
        # A redeploy: the server restarts and the local files are back to the ones in the repo
        storage._mongo = None
        assert post_job.get_profile_stats()["review_count"] == 1
        assert len(storage.all_docs("work_records")) == 2
        assert CustomerMemory().load("+919000000009")["jobs"]

        # A database from before there were other workers: nothing in it changes, and it is all Ravi's
        MongoClient(uri).drop_database("saatchi_test")
        storage._mongo = None
        _reset_data()
        raw = MongoClient(uri)["saatchi_test"]
        old = {"customers": {"_id": "+91555", "name": "Old", "jobs": [], "_seq": 1},
               "calendar": {"_id": "JOB-OLD", "id": "JOB-OLD", "phone": "+91555", "status": "cancelled", "date": "2026-12-01",
                            "start": "2026-12-01T09:00:00+05:30", "end": "2026-12-01T10:00:00+05:30", "_seq": 1}}
        for name, doc in old.items():
            raw[name].insert_one(dict(doc))
        try:
            _check_workers()
        finally:
            storage.outside = workers.RAVI
        for name, doc in old.items():
            assert raw[name].find_one({"_id": doc["_id"]}) == doc
            assert raw[name].count_documents({"_w": None}) and {d.get("_w") for d in raw[name].find()} == {None, "kumar"}
        assert storage.get("customers", "+91555")["name"] == "Old"

        MongoClient(uri).drop_database("saatchi_test")
        storage._mongo = None
        _reset_data()
        try:
            _check_cleanup()
        finally:
            storage.outside = workers.RAVI
    finally:
        config.MONGODB_URI, storage._mongo = "", None
        MongoClient(uri).drop_database("saatchi_test")


def test_done_needs_a_real_booking():
    """A worker cannot make up verified jobs and stars with /done, and cannot wipe out a rating."""
    _reset_data()
    bot, day = _Bot(), datetime.now(workers.tz()).date().isoformat()

    def job(job_id, user, status="booked"):
        storage.add("calendar", {"id": job_id, "date": day, "start": f"{day}T10:00:00+05:30", "end": f"{day}T11:00:00+05:30", "phone": f"+{user}",
                                 "service": "Fan", "address": "Adyar", "status": status})
        record = CustomerMemory().load(f"+{user}")
        bookings.sync_jobs(record)
        CustomerMemory().save(record)
    with mock.patch.multiple(telegram_bot, worker_chat=lambda: "777", call=mock.DEFAULT) as said, mock.patch.object(workers, "current_id", lambda: "kumar"):
        assert telegram_bot.handle_command("777", "777", "/testjob JOB-OLD001", "Ravi")
        assert "sample worker" in said["call"].call_args.kwargs["text"]
    job("JOB-REAL", MEENA), job("JOB-GONE", LEKHA, "cancelled"), job("JOB-OWN", 777)
    before = len(storage.all_docs("work_records"))
    assert "kedaikala" in bot.say(777, "/done JOB-FAKE1 700 super")[0][1] and "cancel" in bot.say(777, "/done JOB-GONE 700")[0][1]
    assert len(storage.all_docs("work_records")) == before
    assert bot.say(777, "/done JOB-REAL 700 ok")[0][0] == str(MEENA)
    bot.say(777, "/done JOB-REAL 750 ok")  # a wrong amount can be corrected until the customer confirms
    with mock.patch.object(telegram_bot, "send_pdf"):
        bot.say(MEENA, "CONFIRM")
    assert "munnadiye confirm" in bot.say(777, "/done JOB-REAL 10 ok")[0][1] and storage.get("work_records", "JOB-REAL")["amount"] == 750
    bot.say(MEENA, "PAID"), bot.say(777, "PAID JOB-REAL"), bot.say(MEENA, "2")
    bot.say(777, "/done JOB-REAL 10 ok")
    assert storage.get("work_records", "JOB-REAL")["rating"] == 2
    # A booking with himself is no customer's word
    stats = post_job.get_profile_stats()
    assert "kanakkula varaadhu" in bot.say(777, "/done JOB-OWN 700 ok")[-1][1]
    with mock.patch.object(telegram_bot, "send_pdf"):
        bot.say(777, "CONFIRM")
    assert storage.get("work_records", "JOB-OWN")["verified_at"] and post_job.get_profile_stats() == stats


def test_length_of_a_job():
    """Every job took one hour: three rooms to paint left the rest of the day open."""
    _reset_data()
    ravi = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
    def hours(key, n, worker=ravi, said=1):
        return workers.job_hours(worker, [{"service_key": key, "quantity": n}], said)
    assert [hours("switch_replace", n) for n in (1, 2, 3)] == [1, 1, 2] and hours("fan_install", 2) == 2 and hours("fan_install", 1, said=4) == 4
    assert workers.job_hours(ravi, None) == 1 and hours("fan_install", 500) == 9 and hours("not_there", 5) == 1
    assert {name for names in signup.TRADES.values() for name in names} >= set(workers.USUAL_HOURS)  # no typing mistake in a name
    u = signup.understand
    assert u("services", "Room painting - 900 - 6 hours\nDoor painting 2.5 hrs\nTap repair - 250 - 1 mani neram, Wall patch - Rs 300") == [
        {"label": "Room painting", "price": 900, "hours": 6}, {"label": "Door painting", "price": None, "hours": 2.5},
        {"label": "Tap repair", "price": 250, "hours": 1}, {"label": "Wall patch", "price": 300}]
    assert u("services", "Room painting - 900 - 20 hours") is None and u("services", "2 hours") is None
    shown = signup._price_list(u("services", "Room painting - 900 - 6 hours, Door painting, Tap repair 250"), "-", "{n} hours", "IN")
    assert shown == "• Room painting: Rs. 900 (6 hours)\n• Door painting: - (3 hours)\n• Tap repair: Rs. 250"
    # A worker who joined before this has no hours on the card
    painter = {**ravi, "rate_card": {"room_painting": {"label": "Room painting", "price": None, "unit": "job"}}}
    assert hours("room_painting", 1, painter) == 8 and hours("room_painting", 3, painter) == 9
    # The model offers only times that fit, and a booking blocks them even when the model says nothing about the length
    day = _future_day(ravi).isoformat()
    runner = ToolRunner(ravi, {**CustomerMemory().load(PHONE), "turns": [PRICE_SHOWN, {**PRICE_SHOWN, "text": "4 fans: Rs. 1400"}]}, "english")
    four = [{"service_key": "fan_install", "quantity": 4}]
    assert len(runner.run("get_free_slots", {"date": day, "items": four})["slots"]) == len(runner.run("get_free_slots", {"date": day})["slots"]) - 3
    assert runner.run("book_job", {"date": day, "start_time": "9:00 AM", "service": "Fan x4", "address": "A-11, Premier Mills, Adyar", "items": four}).get("job_id")
    event = storage.all_docs("calendar")[-1]
    assert (event["start"][11:16], event["end"][11:16]) == ("09:00", "13:00")
    # The website
    with _Site() as site:
        a = site.browser()
        def slots(n):
            return a.http.get("/chat/slots", params={"service": "fan_install", "quantity": n, "date": site.day}).json()["slots"]
        assert len(slots(3)) == len(slots(1)) - 2


def test_number_on_telegram():
    """The worker got no phone number with a booking on Telegram. Now a button sends it, or the customer types it, before the first booking."""
    worker = json.loads((_real_data / "worker.json").read_text(encoding="utf-8"))
    day = _future_day(worker).isoformat()

    def fresh():
        _reset_data()
        limits.model = limits.ModelBudget(sleep=lambda s: None)
        bot = _Bot()
        function = mock.Mock(args={"date": day, "start_time": "10:00 AM", "service": "Fan", "address": "A-11, Premier Mills, Adyar", "items": ONE_FAN})
        function.name = "book_job"
        content = agent_module.types.Content(role="model", parts=[agent_module.types.Part(text="x")])
        bot.agent.client.models.generate_content = mock.Mock(side_effect=[mock.Mock(function_calls=[function], candidates=[mock.Mock(content=content)], text="")])
        record = CustomerMemory().load(f"+{MEENA}")
        storage.add("customers", {**record, "language": "english", "turns": [PRICE_SHOWN]})
        return bot

    def keyboard(bot):
        return json.loads(bot.calls[-1][2].get("reply_markup") or "{}")

    def contact(user_id=MEENA, phone="919876543210"):
        return {"chat": {"id": MEENA}, "from": {"id": MEENA, "first_name": "Meena"}, "contact": {"phone_number": phone, "user_id": user_id}}
    old = limits.model
    try:
        with mock.patch.object(contact_check, "ASKED", (contact_check.channels.WEB, contact_check.channels.TELEGRAM)):
            for how, line in (("button", "+91 98765 43210 (Telegram)"), ("typed", "+91 98765 43210 (Telegram, not verified)"), ("other", "+91 98765 43210 (Telegram, not verified)"),
                              ("abroad", "+1 415-555-0100 (Telegram)")):
                bot = fresh()
                sent = bot.say(MEENA, "Book a fan at 10")
                assert len(sent) == 1 and "mobile number" in sent[0][1] and "form" not in sent[0][1] and not storage.all_docs("calendar"), sent
                assert keyboard(bot)["keyboard"][0][0]["request_contact"] is True
                model = bot.agent.client.models.generate_content
                asked = model.call_count
                sent = bot.say(MEENA, "my number is 98765 43210") if how == "typed" else bot.run(
                    message=contact(*{"other": (5,), "abroad": (MEENA, "+1 415 555 0100")}.get(how, ())))
                assert model.call_count == asked and len(storage.all_docs("calendar")) == 1, (how, sent)  # the AI model never gets the number
                to = {chat: text for chat, text in sent}
                assert "confirmed" in to[str(MEENA)] and line in to["777"], sent
                record = CustomerMemory().load(f"+{MEENA}")
                assert "98765" not in str(record["turns"]) and "98765" not in context._memory_block(record) and not contact_check.needed(record)
                assert line in reminders.worker_text(storage.all_docs("calendar")[0])
            # Nobody asked for a number: a message with one is a message like any other
            assert contact_check.typed(CustomerMemory().load("+1"), "9876543210") is None
            # The worker is asked something before there is a number: the customer is asked for it, and the worker gets it later
            bot = fresh()
            runner = ToolRunner(worker, CustomerMemory().load(f"+{MEENA}"), "english")
            runner.run("escalate_to_worker", {"kind": "other", "reason": "x", "summary": "Warranty question"})
            assert runner.needs_contact and contact_check.current(runner.record)
            CustomerMemory().save(runner.record)
            sent = bot.run(message=contact())
            assert keyboard(bot) == {"remove_keyboard": True} or any(json.loads(p.get("reply_markup") or "{}") == {"remove_keyboard": True} for _, _, p in bot.calls), bot.calls
            assert storage.all_docs("worker_inbox")[-1]["customer_contact"] == "Phone: +91 98765 43210 (Telegram)"
            # The worker's own account is no customer
            worker_says = contact()
            worker_says["chat"]["id"] = worker_says["from"]["id"] = 777
            assert bot.run(message=worker_says) == [] and storage.get("customers", "+777") is None
            for lang in language.ALL:
                assert set(contact_check.TEXTS[lang]) == set(contact_check.TEXTS["english"]) and contact_check.keyboard(lang)
    finally:
        limits.model = old


NUMBER = "+919876543210"


def _proven(customer_id, verified=True, **more):
    """A customer whose number Telegram confirmed, or who only typed it."""
    record = {**CustomerMemory().load(customer_id), "contact": {"phone": NUMBER, "verified": verified, "at": "2027-01-01T10:00:00+05:30"}, **more}
    CustomerMemory().save(record)
    return record


def _job(customer_id, day, hour="10:00", address="12, Gandhi Street, Adyar"):
    job = calendar_tool.book(workers.current(), customer_id, day, hour, 1, "Fan repair", address, "")
    record = CustomerMemory().load(customer_id)
    bookings.sync_jobs(record)
    CustomerMemory().save({**record, "address": address})
    return job["job_id"]


def test_same_person_on_every_channel():
    """Booked on Telegram, then writes on WhatsApp with the same number: known there, and can change the booking."""
    with _WhatsApp() as wa:
        day = _future_day(workers.current(), 7).isoformat()
        _proven(f"+{MEENA}", name="Meena", language="english", preferences=["evenings"], notes=[{"text": "has a dog", "at": "x"}])
        job = _job(f"+{MEENA}", day)
        stranger = calendar_tool.book(workers.current(), "+4444", day, "14:00", 1, "Wiring", "Secret Street", "")["job_id"]
        me = f"whatsapp:{NUMBER}"
        record = wa.agent._load(me)
        block = context._memory_block(record)
        assert all(w in block for w in ("Name: Meena", "Gandhi Street", "evenings", "has a dog", job)) and stranger not in block and "Secret" not in block
        assert [e["id"] for e in bookings.upcoming(me)] == [job]
        CustomerMemory().save(record)
        # The work is finished: the one who booked it is asked, although both memories have the job now
        assert post_job.find_job_owner(job)[0] == str(MEENA)
        # No number shown, another number, or another worker: a stranger
        for other in ("whatsapp:IN.55", "whatsapp:+919876543211", "whatsapp:+19876543210"):
            assert same_person.ids(other) == {other} and not wa.agent._load(other)["jobs"]
        _add_kumar()
        with workers.acting_for("kumar"):
            assert not wa.agent._load(me)["jobs"] and wa.agent._load(me)["name"] is None and same_person.ids(me) == {me}
        assert bookings.cancel(me, stranger)["result"] == bookings.NOT_FOUND
        assert bookings.cancel(me, job)["result"] == bookings.CANCELLED and storage.get("calendar", job)["phone"] == f"+{MEENA}"


def test_typed_number_opens_nothing():
    """Somebody types another person's number on the website: they see and change nothing, and the real customer does not get theirs."""
    with _Site() as site:
        _proven(f"+{MEENA}", name="Meenakshi", address="99, Secret Street, Adyar", notes=[{"text": "key under the mat", "at": "x"}])
        job = _job(f"+{MEENA}", site.day, "14:00", "99, Secret Street, Adyar")
        a, b = site.browser(), site.browser()
        for browser, phone in ((a, "98765 43210"), (b, "91234 56789")):
            browser.book(site.day, "10:00" if browser is a else "11:00", quantity=1, total=350)
            browser.contact(name="Thief", phone=phone)
        known, unknown = (re.sub(r"JOB-\w+|1[01]:00|\+91 \d+ \d+|\d{4}-\d\d-\d\dT[\d:+]+", "", "".join(m["text"] for m in x.state()["messages"])) for x in (a, b))
        assert known == unknown  # not even a hint that the number is known
        a.say("What is my address?")
        asked = str(site.model.call_args)
        assert not any(w in asked + str(a.state()) for w in ("Secret", "Meenakshi", "under the mat", job))
        assert bookings.cancel(a.id, job)["result"] == bookings.NOT_FOUND and same_person.ids(a.id) == {a.id}
        assert same_person.ids(f"+{MEENA}") == {f"+{MEENA}"} and len(bookings.upcoming(f"+{MEENA}")) == 1
        # The same on Telegram: a number that was typed, or one of a forwarded contact
        _proven("+4444", verified=False)
        assert same_person.ids("+4444") == {"+4444"}
    for more, proven in (({}, True), ({"forward_origin": {"type": "user"}}, False)):
        _reset_data()
        bot = _Bot()
        bot.run(message={"chat": {"id": MEENA}, "from": {"id": MEENA, "first_name": "Meena"}, "contact": {"phone_number": "919876543210", "user_id": MEENA}, **more})
        assert storage.get("customers", f"+{MEENA}")["contact"]["verified"] is proven


def test_website_code():
    """/webcode on Telegram, typed on the website: the same person."""
    with _Site() as site, mock.patch.object(web_code, "_wrong", limits.Window(5, 3600)), mock.patch.object(web_code, "_wrong_all", limits.Window(30, 3600)):
        bot = _Bot()

        def code():
            return re.search(r"WEB-\d{6}", bot.say(MEENA, "/webcode")[0][1])[0]
        storage.add("customers", {**CustomerMemory().load(f"+{MEENA}"), "language": "english"})
        assert "mobile number" in bot.say(MEENA, "/webcode")[0][1] and "request_contact" in bot.calls[-1][2]["reply_markup"]
        _proven(f"+{MEENA}", name="Meenakshi", language="english")
        job = _job(f"+{MEENA}", site.day, "14:00")
        # A booking is waiting for a number: the code is enough, and the saved address is offered
        a = site.browser()
        a.book(site.day, "10:00")
        old, new = code(), code()
        assert "wrong" in a.say(old) and job not in str(a.state())  # only the newest one counts
        reply = a.say(new.lower().replace("-", " "))
        assert "Welcome back" in reply and site.model.call_count == 0, reply
        state = a.state()
        assert state["has_contact"] and state["form"] == "" and "Gandhi Street" in state["address"]
        assert {e["id"] for e in bookings.upcoming(a.id)} >= {job} and same_person.ids(a.id) == {a.id, f"+{MEENA}"}
        assert web_code.TEXTS["english"]["linked"] not in site.browser().say(new)  # it works once
        # Without a waiting booking: the bookings are shown. The AI model hears neither name nor number
        b = site.browser()
        assert job in b.say(code())
        b.say("Hi")
        asked = str(site.model.call_args)
        assert job in asked and "Meenakshi" not in asked and "43210" not in asked and "WEB-" not in asked
        # Too old, for another worker, and guessing
        late = code()
        with mock.patch.object(web_code.time, "monotonic", lambda: 10 ** 9):
            assert web_code.use("x", late[4:]) == ("", "wrong")
        right = code()
        _add_kumar()
        with workers.acting_for("kumar"):
            assert web_code.use("y", right[4:]) == ("", "wrong")
        c = site.browser()
        wrong = f"WEB-{(int(right[4:]) + 1) % 1000000:06}"
        assert all("wrong" in c.say(wrong) for _ in range(5)) and "Too many" in c.say(wrong) and "Too many" in c.say(right)
        # Changing the number on the website to one that is only typed ends it
        b.contact(phone="91234 56789")
        assert same_person.ids(b.id) == {b.id}
        for pin in ("600020", "web", "WEB-12345", "my code is WEB-123456"):
            assert web_code.typed(pin) == ""
    for lang in language.ALL:
        assert set(web_code.TEXTS[lang]) == set(web_code.TEXTS["english"])


def test_deleting_a_person_of_two_channels():
    _reset_data()
    day = _future_day(workers.current(), 7).isoformat()
    _proven(f"+{MEENA}", name="Meena")
    _job(f"+{MEENA}", day)
    CustomerMemory().save({**CustomerMemory().load(f"whatsapp:{NUMBER}"), "name": "Meena"})
    _proven("+4444", verified=False, name="Typed the same number")
    wanted = cleanup.code(workers.RAVI, f"whatsapp:{NUMBER}")
    question = cleanup._question(wanted)[0]
    assert "telegram, whatsapp" in question and "Customers: 2, bookings: 1" in question, question
    with mock.patch.object(cleanup, "send_backup", lambda: True):
        cleanup._delete(wanted)
    assert [c["_id"] for c in storage.all_docs("customers")] == ["+4444"] and not storage.all_docs("calendar")


def test_same_person_mongodb():
    uri = os.getenv("TEST_MONGODB_URI")
    if not uri:
        return
    _reset_data()
    with mock.patch.object(storage, "DB_NAME", "saatchi_test"), mock.patch.object(config, "MONGODB_URI", uri), mock.patch.object(storage, "_mongo", None):
        db = storage._backend().db
        try:
            _add_kumar()
            for worker_id in (workers.RAVI, "kumar"):
                with workers.acting_for(worker_id):
                    me = f"+{MEENA}{len(worker_id)}"
                    _proven(me, name=worker_id)
                    _proven("+4444", verified=False)
                    CustomerMemory().save(CustomerMemory().load(f"whatsapp:{NUMBER}"))
                    job = _job(me, _future_day(workers.current(), 7).isoformat())
                    assert same_person.ids(f"whatsapp:{NUMBER}") == {me, f"whatsapp:{NUMBER}"} and same_person.ids("+4444") == {"+4444"}
                    assert [e["id"] for e in bookings.upcoming(f"whatsapp:{NUMBER}")] == [job]
        finally:
            db.client.drop_database("saatchi_test")


if __name__ == "__main__":
    test_phone(); test_knowledge(); test_storage_json(); test_storage_mongodb(); test_calendar_and_quote(); test_relative_dates(); test_reminders()
    test_language(); test_large_quote_always_gets_buttons(); test_worker_only_commands(); test_accidental_rating()
    test_cancel_and_move(); test_reminder_stops_after_cancel(); test_agent_never_claims_a_change_that_did_not_happen()
    test_find_a_worker(); test_work_without_a_price(); test_letters(); test_joining_on_the_website(); test_pages_of_other_workers(); test_ticket_text(); test_ticket_buttons(); test_name_and_number_go_only_to_the_worker()
    test_address_form(); test_missing_part_of_a_typed_address_is_asked_once()
    test_leave_and_summary(); test_leave_words(); test_leave_by_voice_through_the_bot_loop()
    test_worker_rejects_a_booking(); test_worker_reminders(); test_summary_inquiries_and_payments()
    test_work_entry(); test_work_entry_for_another_worker()
    test_past_jobs_are_not_upcoming(); test_notdone(); test_invoice_upi_id()
    test_chosen_language_in_every_message(); test_ai_language(); test_hindi_ratings(); test_invoice_pdf_stays_in_english()
    test_language_through_the_bot_loop(); test_unanswered_message_goes_to_the_worker()
    test_voice_note_goes_to_the_worker_when_it_cannot_be_read(); test_returning_customer_confirms_the_address()
    test_same_work_price_and_times(); test_all_bookings_are_listed_and_cancelled()
    test_channels(); test_many_customers_at_the_same_time(); test_test_jobs_are_not_on_the_profile()
    test_website_booking(); test_website_chat(); test_limit_is_shared_between_workers(); test_website_limits(); test_mobile_numbers()
    test_website_after_the_job(); test_worker_page(); test_saatchi_home_page()
    test_worker_is_asked_once(); test_translation_between_customer_and_worker(); test_every_country(); test_a_worker_in_another_country(); test_sign_up_answers(); test_joining_through_the_bot_loop()
    test_workers_keep_their_data_apart(); test_workers_every_entrance_says_whose_data()
    test_late_change_is_decided_by_the_worker(); test_worker_replies_on_telegram(); test_worker_replies_on_the_website()
    test_whatsapp_webhook(); test_whatsapp_customers(); test_whatsapp_messages()
    test_consent_in_the_chats(); test_consent_on_the_website(); test_bot_goes_on_after_an_error(); test_alerts(); test_payment_reminders(); test_cleanup()
    test_done_needs_a_real_booking(); test_length_of_a_job(); test_number_on_telegram()
    test_same_person_on_every_channel(); test_typed_number_opens_nothing(); test_website_code(); test_deleting_a_person_of_two_channels(); test_same_person_mongodb()
    print("All offline tests passed")
