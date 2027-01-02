"""The worker's day: the morning summary (jobs, new inquiries, payments), and leave days ("naalaiku leave").

A leave day is a document in worker_days. calendar_tool.free_slots() gives no times on such a day.
Dates are worked out here from the time the worker sent the message, never by the AI model.
"""
import json
import re
import urllib.error
from datetime import date, datetime, time as clock, timedelta

from . import calendar_tool, contact_check, storage, worker_jobs, workers


# The summary goes out at 7 AM, or later in the morning when the server was not running then
SUMMARY_START, SUMMARY_END = clock(7, 0), clock(12, 0)
SUMMARY_SENT = "summary_sent"

BLOCK, MOVE, KEEP = "leave-yes", "leave-move", "leave-no"  # button data: "leave-yes:2027-01-05"


def _day_text(day: date) -> str:
    return f"{day:%A} {day.day} {day:%B}"


def jobs_on(day: date, now: datetime | None = None) -> list[dict]:
    """Booked jobs on a day, earliest first. With now, only those that are not over yet."""
    jobs = [e for e in storage.all_docs("calendar") if e["date"] == day.isoformat() and e["status"] == "booked"
            and (now is None or datetime.fromisoformat(e["end"]) > now)]
    return sorted(jobs, key=lambda e: datetime.fromisoformat(e["start"]))


def _job_lines(jobs: list[dict]) -> str:
    lines = []
    for e in jobs:
        start = datetime.fromisoformat(e["start"])
        name = (storage.get("customers", e["phone"]) or {}).get("name") or "Customer"
        line = f"🕘 {start.strftime('%I:%M %p').lstrip('0')} - {e['service']}\n{name}, {e['address']}\n{e['id']}"
        contact = contact_check.worker_line(storage.get("customers", e["phone"]))
        if contact:
            line += f"\n{contact}"
        details = (e.get("details") or "").strip()
        if details and details != e["service"]:
            line += f"\nNote: {details[:200]}"
        lines.append(line)
    return "\n\n".join(lines)


def is_leave(day: date) -> bool:
    return bool((storage.get("worker_days", day.isoformat()) or {}).get("leave"))


def _set_leave(day: date, leave: bool) -> None:
    storage.create("worker_days", {"date": day.isoformat()})
    if not storage.change_if("worker_days", day.isoformat(), {}, {"leave": leave}):
        raise RuntimeError("leave was not saved")


# --- Morning summary -----------------------------------------------------------------------------------------------

MAX_OLD_JOBS = 10


def unfinished_before(day: date) -> list[dict]:
    """Jobs from earlier days that were neither cancelled nor closed with /done, oldest first."""
    done = {r["job_id"] for r in storage.all_docs("work_records")}
    jobs = [e for e in storage.all_docs("calendar")
            if e["date"] < day.isoformat() and e["status"] == "booked" and e["id"] not in done]
    return sorted(jobs, key=lambda e: datetime.fromisoformat(e["start"]))


def close_not_done(job_id: str, note: str = "", now: datetime | None = None) -> str:
    """/notdone: close a past job that never happened. Returns the answer for the worker; the customer hears nothing.
    The booking is kept with the status "not_done". No work record is made, so it is never a verified job."""
    now = now or datetime.now(workers.tz())
    job_id = job_id.strip().upper()
    event = storage.get("calendar", job_id)
    if not event:
        return workers.say(f"Job ID {job_id} kedaikala. Correct ID podunga.", f"I cannot find {job_id}. Please check the job ID.")
    if storage.get("work_records", job_id):
        return workers.say(f"{job_id} munnadiye /done pottachu, so edhuvum maathala.", f"{job_id} is already closed with /done, so nothing was changed.")
    if event["status"] != "booked":
        state = {"cancelled": "cancel aagiduchu", "not_done": "\"not done\" nu close aagiduchu"}.get(event["status"], "close aagiduchu")
        closed = {"cancelled": "cancelled", "not_done": "closed as \"not done\""}.get(event["status"], "closed")
        return workers.say(f"{job_id} munnadiye {state}.", f"{job_id} is already {closed}.")
    start = datetime.fromisoformat(event["start"])
    if start > now:
        at = f"{_day_text(start.date())}, {start.strftime('%I:%M %p').lstrip('0')}"
        return workers.say(f"{job_id} innum varapora job ({at}), so /notdone poda mudiyaadhu. Cancel panna illa vera neram maatha: /reject {job_id}",
                           f"{job_id} is still to come ({at}), so /notdone is not possible. To cancel or move it: /reject {job_id}")
    changes = {"status": "not_done", "not_done_at": now.isoformat(timespec="seconds")}
    if note:
        changes["not_done_note"] = note[:300]
    if not storage.change_if("calendar", job_id, {"status": "booked", "start": event["start"]}, changes):
        return workers.say(f"{job_id} ippo dhaan maarirukku. Thirumba try pannunga.", f"{job_id} has just changed. Please try again.")
    return workers.say(f"✅ {job_id} \"not done\" nu close pannitten. Customer-ku edhuvum anuppala.", f"✅ {job_id} is closed as \"not done\". The customer gets no message.")


def _old_jobs_text(day: date) -> str:
    jobs = unfinished_before(day)
    if not jobs:
        return ""
    lines = []
    for e in jobs[:MAX_OLD_JOBS]:
        d = date.fromisoformat(e["date"])
        name = (storage.get("customers", e["phone"]) or {}).get("name") or "Customer"
        lines.append(f"• {e['id']} - {d.day} {d:%B}, {name[:30]}, {e['service'][:60]}")
    if len(jobs) > MAX_OLD_JOBS:
        lines.append(workers.say(f"• Innum {len(jobs) - MAX_OLD_JOBS} job irukku", f"• and {len(jobs) - MAX_OLD_JOBS} more"))
    first = jobs[0]["id"]
    return (workers.say("\n\n📌 Mudikkaadha pazhaya jobs:\n", "\n\n📌 Earlier jobs that are still open:\n") + "\n".join(lines)
            + workers.say(f"\n\nVelai mudinjirundha close pannunga, e.g.\n/done {first} 700 velai mudinjadhu\n\nVelai nadakkalana:\n/notdone {first}",
                          f"\n\nIf the work is finished, close it, e.g.\n/done {first} 700 work finished\n\nIf it did not happen:\n/notdone {first}"))


MAX_LINES = 5


def inquiries_text(now: datetime, worker_chat_id: str = "") -> str:
    """Who wrote in the last 24 hours and has no booking, and which requests wait for the worker's YES or NO. '' without any."""
    since = (now - timedelta(days=1)).isoformat()
    booked = {e["phone"] for e in storage.all_docs("calendar") if e["status"] == "booked" and datetime.fromisoformat(e["end"]) > now
              or (e.get("booked_at") or "") > since}
    lines = []
    for c in storage.all_docs("customers"):
        said = [t["text"] for t in c.get("turns") or [] if t["role"] == "user" and since < t.get("at", "") <= now.isoformat()]
        if not said or c["_id"] in booked or c["_id"] == f"+{worker_chat_id}":
            continue
        contact = contact_check.worker_line(c)
        lines.append(f"• {(c.get('name') or workers.say('Pudhu customer', 'New customer'))[:30]}: \"{' '.join(said[0].split())[:80]}\"" + (f"\n  {contact}" if contact else ""))
    parts = []
    if lines:
        more = workers.say(f"\n• Innum {len(lines) - MAX_LINES} per", f"\n• and {len(lines) - MAX_LINES} more") if len(lines) > MAX_LINES else ""
        parts.append(workers.say("💬 Pudhu inquiries, innum book pannala", "💬 New inquiries without a booking") + f" ({len(lines)}):\n" + "\n".join(lines[-MAX_LINES:]) + more)
    # As long as the customer's answer counts, see README
    recent = (now - timedelta(days=14)).isoformat()
    open_ = [t for t in storage.all_docs("worker_inbox") if t.get("kind") in ("job", "emergency", "change") and not t.get("answered") and not t.get("replaced") and t.get("at", "") > recent]
    if open_:
        parts.append(workers.say("🙋 Unga YES / NO-ku wait panraanga", "🙋 Waiting for your YES or NO") + f" ({len(open_)}):\n" + "\n".join(
            f"• {(t.get('customer_name') or workers.say('Pudhu customer', 'New customer'))[:30]}: {t['summary'][:80]}" for t in open_[-MAX_LINES:]))
    return "\n\n".join(parts)


def payments_text() -> str:
    """Finished jobs that are not paid, without tests. '' without any."""
    records = [r for r in storage.all_docs("work_records") if not r.get("paid") and not r.get("test") and r.get("amount")]
    unpaid = [r for r in records if r.get("status") == "verified"]
    unsure = [r for r in records if r.get("status") == "awaiting_confirmation"]
    parts = []
    for title, found in ((workers.say("💰 Baaki payment: ", "💰 Open payments: ") + workers.money_short(sum(r["amount"] for r in unpaid)), unpaid),
                         (workers.say("⏳ Customer innum CONFIRM pannala", "⏳ Not confirmed by the customer yet"), unsure)):
        if not found:
            continue
        lines = [f"• {workers.money_short(r['amount'])} - {r['customer_name'][:30]}, {r['service'][:40]}, {r['job_id']}"
                 + (workers.say(" (pay pannitten nu sonnaanga, check pannunga)", " (they say they have paid, please check)") if r.get("customer_says_paid") else "") for r in found[-MAX_LINES:]]
        if len(found) > MAX_LINES:
            lines.append(workers.say(f"• Innum {len(found) - MAX_LINES} job", f"• and {len(found) - MAX_LINES} more"))
        parts.append(f"{title} ({len(found)} job)\n" + "\n".join(lines))
    if unpaid:
        parts.append(workers.say("Panam vandhadhum anuppunga, e.g.", "When the money has arrived, send e.g.") + f"\nPAID {unpaid[-1]['job_id']}")
    return "\n\n".join(parts)


def summary_text(day: date, now: datetime | None = None, worker_chat_id: str = "") -> str:
    """now: when it is sent, for the inquiries. Without it 7 AM of that day."""
    now = now or datetime.combine(day, SUMMARY_START, workers.tz())
    rest = _old_jobs_text(day) + "".join(f"\n\n{part}" for part in (inquiries_text(now, worker_chat_id), payments_text()) if part)
    return _today_text(day)[:max(4000 - len(rest), 500)] + rest[:3500]  # Telegram allows 4096 characters


def _today_text(day: date) -> str:
    jobs = jobs_on(day)
    text = workers.say("☀️ Kaalai vanakkam! Innaiku", "☀️ Good morning! Today is") + f" {_day_text(day)}.\n\n"
    if is_leave(day):
        text += workers.say("🏖️ Innaiku neenga leave.", "🏖️ You are on leave today.") + "\n\n"
        if not jobs:
            return text.strip()
        text += workers.say("⚠️ Aana indha jobs innum booked-aa irukku:", "⚠️ But these jobs are still booked:") + "\n\n"
    elif not jobs:
        return text + workers.say("Innaiku job edhuvum book aagala.", "No job is booked today.")
    else:
        text += workers.say(f"Innaiku {len(jobs)} job:", f"Jobs today: {len(jobs)}") + "\n\n"
    return text + _job_lines(jobs)


def send_summary(send, worker_chat_id: str, now: datetime | None = None) -> bool:
    """Send today's jobs to the worker, once a day. True when it was sent now."""
    now = now or datetime.now(workers.tz())
    if not worker_chat_id or not SUMMARY_START <= now.time() < SUMMARY_END:
        return False
    key = now.date().isoformat()
    if (storage.get("worker_days", key) or {}).get(SUMMARY_SENT):
        return False
    text = summary_text(now.date(), now, worker_chat_id)
    storage.create("worker_days", {"date": key})
    # Claim before sending: during a redeploy two servers run together, and only one may send
    if not storage.claim("worker_days", key, SUMMARY_SENT):
        return False
    try:
        send(worker_chat_id, text)
    except Exception as e:
        # 400/403: the worker blocked the bot, so trying again every minute cannot help
        if not (isinstance(e, urllib.error.HTTPError) and e.code in (400, 403)):
            storage.release("worker_days", key, SUMMARY_SENT)
        raise
    print("Morning summary sent")
    return True


# --- Leave ---------------------------------------------------------------------------------------------------------

_LEAVE = re.compile(r"\b(?:leave|leavu|leev|leevu|holiday|days? off)\b(?!\s+(?:it|the|that|this|me|them)\b)|லீவ|விடுமுறை", re.IGNORECASE)
_LEAVE_WORD = r"(?:\b(?:leave|leavu|leev|leevu|holiday|days? off)\b|லீவ\S*|விடுமுறை\S*)"
_UNDO_WORD = (r"(?:\b(?:cancel|illa|illai|illaa|vendam|vendaam|venam|venaam|remove|not|no)\b"
              r"|இல்ல|வேண்டாம்|வேணாம்|ரத்து|கேன்சல்)")
_UNDO = re.compile(rf"{_LEAVE_WORD}[\s\-,.a]*{_UNDO_WORD}|{_UNDO_WORD}\s+(?:\w+\s+)?{_LEAVE_WORD}", re.IGNORECASE)
# Longest first: "naalai marunaal" must not also count as "naalai"
_DAYS = [
    (2, re.compile(r"\b(?:na+la+i?(?:kk?u)?\s+ma+runaa?l|na+lan+a+i?kk?u|day after tomorrow)\b"
                   r"|நாளை(?:க்கு)?\s*மறு\s*நாள்|நாளன்னைக்கு|நாளான்னைக்கு", re.IGNORECASE)),
    (1, re.compile(r"\b(?:na+la+i?(?:kk?[ui])?|tomorrow|tmrw)\b|நாளைக்கு|நாளைக்கி|நாளை", re.IGNORECASE)),
    (0, re.compile(r"\b(?:inn?aii?kk?u|inn?ikk?u|indru|today)\b|இன்னைக்கு|இன்னிக்கு|இன்று", re.IGNORECASE)),
]


def parse_leave(text: str, sent_at: datetime) -> tuple[str, date | None] | None:
    """('block' or 'undo', day), ('ask', None) when it is about leave but not clear, None when it is not about leave."""
    if not _LEAVE.search(text):
        return None
    days, rest = [], text
    for n, pattern in _DAYS:
        rest, found = pattern.subn(" ", rest)
        if found:
            days.append(n)
    if len(days) != 1 or "?" in text:
        return "ask", None
    return ("undo" if _UNDO.search(rest) else "block"), sent_at.astimezone(workers.tz()).date() + timedelta(days=days[0])


def _blocked_text(day: date, jobs: list[dict]) -> str:
    text = workers.say(f"🏖️ {_day_text(day)} leave pottachu. Andha naal pudhu booking edukka maatten.",
                       f"🏖️ {_day_text(day)} is now a day off. I take no new bookings for it.")
    if jobs:
        text += workers.say("\n\n⚠️ Indha jobs innum booked-aa irukku. Customers-kitta naan sollala. Neenga pesunga, illa /reject use pannunga:\n\n",
                            "\n\n⚠️ These jobs are still booked. I have not told the customers. Please talk to them, or use /reject:\n\n") + _job_lines(jobs)
    return (text[:3800] + workers.say("\n\nLeave vendamna, andha naala solli \"leave cancel\" nu anuppunga.",
                                      "\n\nTo work after all, send the day and \"leave cancel\", e.g. tomorrow leave cancel."))[:4000]


def _help_text(today: date) -> str:
    leaves = sorted(d["date"] for d in storage.all_docs("worker_days") if d.get("leave") and d["date"] >= today.isoformat())
    listed = "\n".join(f"• {_day_text(date.fromisoformat(d))}" for d in leaves) or workers.say("Edhuvum illa", "None")
    return workers.say("Leave-la endha maatramum pannala. Oru naal mattum solli anuppunga:\n"
            "• innaiku leave\n• naalaiku leave\n• naalai marunaal leave\n• naalaiku leave cancel\n\n"
            f"Ippo irukkura leave:\n{listed}",
            "I have not changed any day off. Please send one day only:\n"
            "• today leave\n• tomorrow leave\n• day after tomorrow leave\n• tomorrow leave cancel\n\n"
            f"Your days off now:\n{listed}")


def handle_message(call, chat_id: str, text: str, sent_at: datetime | None = None) -> bool:
    """A text or voice message from the worker. True when it was about leave.
    Only telegram_bot.handle_command() may call this, after checking the account."""
    now = datetime.now(workers.tz())
    parsed = parse_leave(text, sent_at or now)
    if not parsed:
        return False
    action, day = parsed
    params = {}
    if action == "ask" or day < now.date():
        reply = _help_text(now.date())
    elif action == "undo":
        if is_leave(day):
            _set_leave(day, False)
            reply = workers.say(f"✅ {_day_text(day)} leave cancel pannitten. Andha naal booking edukkalaam.",
                                f"✅ {_day_text(day)} is a working day again. I take bookings for it.")
        else:
            reply = workers.say(f"{_day_text(day)} leave podala, so edhuvum maathala.", f"{_day_text(day)} was no day off, so nothing was changed.")
    else:
        with calendar_tool.lock:  # nobody can book this day between the check and the block
            already, jobs = is_leave(day), jobs_on(day, now)
            if not already and not jobs:
                _set_leave(day, True)
        if already and not jobs:
            reply = workers.say(f"{_day_text(day)} munnadiye leave dhaan.", f"{_day_text(day)} is already a day off.")
        elif jobs:
            state = "munnadiye leave dhaan. Aana" if already else "Innum leave podala."
            state_en = "It is already a day off. But shall" if already else "The day off is not set yet. Shall"
            booked = workers.say(f"⚠️ {_day_text(day)} {len(jobs)} job book aagirukku:", f"⚠️ Jobs booked on {_day_text(day)}: {len(jobs)}")
            reply = (f"{booked}\n\n{_job_lines(jobs)}"[:3500]
                     + workers.say(f"\n\n{state} indha jobs-a adutha free naal-ku maathi, customers-ku naan sollatuma?",
                                   f"\n\n{state_en} I move these jobs to the next free day and tell the customers?"))
            rows = [[{"text": workers.say("🔁 Leave podu, jobs-a maathu", "🔁 Day off, move the jobs"), "callback_data": f"{MOVE}:{day.isoformat()}"}]]
            if not already:
                rows.append([{"text": workers.say("🏖️ Leave mattum podu", "🏖️ Only set the day off"), "callback_data": f"{BLOCK}:{day.isoformat()}"}])
            rows.append([{"text": workers.say("❌ Vendam", "❌ No"), "callback_data": f"{KEEP}:{day.isoformat()}"}])
            params["reply_markup"] = json.dumps({"inline_keyboard": rows})
        else:
            reply = _blocked_text(day, [])
    call("sendMessage", chat_id=chat_id, text=reply, **params)
    return True


def is_leave_tap(query: dict) -> bool:
    return (query.get("data") or "").partition(":")[0] in (BLOCK, MOVE, KEEP)


def handle_tap(call, query: dict, allowed: bool) -> None:
    """A tap on the leave buttons. allowed: the worker's own account tapped it."""
    answer, _, day_text = query["data"].partition(":")
    new_text = ""
    if not allowed:
        note = workers.say("Worker mattum dhaan answer panna mudiyum.", "Only the worker can answer this.")
    else:
        now = datetime.now(workers.tz())
        day = date.fromisoformat(day_text)
        if day < now.date():
            note = new_text = workers.say(f"{_day_text(day)} mudinjiduchu, edhuvum maathala.", f"{_day_text(day)} is over, nothing was changed.")
        elif answer == KEEP:
            note = workers.say("Leave podala.", "No day off.")
            new_text = workers.say(f"{_day_text(day)}: indha request-la leave podala.", f"{_day_text(day)}: no day off was set here.")
            if is_leave(day):
                note = new_text = workers.say(f"{_day_text(day)} munnadiye leave pottachu.", f"{_day_text(day)} is already a day off.")
        else:
            with calendar_tool.lock:
                _set_leave(day, True)
                jobs = jobs_on(day, now)
            note, new_text = workers.say("Leave pottachu.", "Day off set."), _blocked_text(day, jobs)
            if answer == MOVE:  # the leave is saved, so nothing is moved to this day
                done = worker_jobs.moved_text(*worker_jobs.move_day(workers.current(), day, now))
                new_text = "\n\n".join(t for t in (_blocked_text(day, []), done) if t)[:4000]
    message = query.get("message") or {}
    for method, params in (
        ("answerCallbackQuery", {"callback_query_id": query["id"], "text": note}),
        ("editMessageText", {"chat_id": (message.get("chat") or {}).get("id"), "message_id": message.get("message_id"),
                             "text": new_text}),
    ):
        if method == "editMessageText" and not new_text:
            continue
        try:
            call(method, **params)
        except Exception as e:  # only the worker's screen: the leave is already saved
            print(method, "failed:", type(e).__name__)
