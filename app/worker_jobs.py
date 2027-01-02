"""The worker cannot come: cancel a booking or move it to another time, and tell the customer.

Nothing changes before the worker tapped a button that says what will happen. One atomic write changes the booking and leaves
the message for the customer on it (customer_notice). send_customer_notices() delivers and retries it, so a network
problem never leaves a customer waiting for somebody who will not come.

call(method, **params) is the Telegram API function from telegram_bot.py.
"""
import json
from datetime import date, datetime, timedelta

from . import bookings, calendar_tool, channels, language, reminders, storage, workers
from .memory import CustomerMemory, customer_lock

DAYS_AHEAD = 14  # how far a new time is looked for

# Button data: "wj-ask:JOB-4E094E". The others also carry the start the worker saw, and "wj-mv" the new one, in a short form:
# with the worker's ID in front (routing.py) Telegram allows 64 characters
ASK, MOVE, CANCEL, KEEP = "wj-ask", "wj-mv", "wj-no", "wj-ok"
_SHORT = "%y%m%d%H%M"

REJECTED, MOVED = "rejected", "moved"
_TEXTS = {
    language.ENGLISH: {
        REJECTED: "❌ Sorry, {worker} cannot come for this booking, so it is cancelled.\n\nWork: {service}\nTime: {when}\nJob ID: {job_id}\n\n"
                  "Tell me another day and time, and I will book it again.",
        MOVED: "🔁 Sorry, {worker} cannot come at the booked time, so your booking is moved.\n\nWork: {service}\nOld time: {old_when}\n"
               "New time: {when}\nJob ID: {job_id}\n\nIf the new time does not suit you, tell me another time, or cancel it here.",
    },
    language.TANGLISH: {
        REJECTED: "❌ Sorry, {worker}-aala indha booking-ku vara mudiyala, so idhu cancel aagiduchu.\n\nVelai: {service}\nNeram: {when}\n"
                  "Job ID: {job_id}\n\nVera naal, neram sollunga, thirumba book pannidaren.",
        MOVED: "🔁 Sorry, {worker}-aala book panna nerathula vara mudiyala, so unga booking-a maathirukkom.\n\nVelai: {service}\n"
               "Pazhaya neram: {old_when}\nPudhu neram: {when}\nJob ID: {job_id}\n\n"
               "Pudhu neram sari varalana, vera neram sollunga, illa inga cancel pannunga.",
    },
    language.TAMIL: {
        REJECTED: "❌ மன்னிக்கவும், {worker} இந்த புக்கிங்கிற்கு வர முடியாததால் இது ரத்து செய்யப்பட்டது.\n\nவேலை: {service}\nநேரம்: {when}\n"
                  "Job ID: {job_id}\n\nவேறு நாளும் நேரமும் சொல்லுங்கள், மீண்டும் புக் செய்கிறேன்.",
        MOVED: "🔁 மன்னிக்கவும், {worker} புக் செய்த நேரத்தில் வர முடியாததால் உங்கள் புக்கிங் மாற்றப்பட்டது.\n\nவேலை: {service}\n"
               "பழைய நேரம்: {old_when}\nபுதிய நேரம்: {when}\nJob ID: {job_id}\n\n"
               "புதிய நேரம் சரிவராவிட்டால் வேறு நேரம் சொல்லுங்கள், அல்லது இங்கேயே ரத்து செய்யுங்கள்.",
    },
    language.HINDI: {
        REJECTED: "❌ माफ़ कीजिए, {worker} इस बुकिंग के लिए नहीं आ सकते, इसलिए यह रद्द हो गई है।\n\nकाम: {service}\nसमय: {when}\nJob ID: {job_id}\n\n"
                  "कोई और दिन और समय बताइए, मैं फिर से बुक कर दूँगा।",
        MOVED: "🔁 माफ़ कीजिए, {worker} बुक किए गए समय पर नहीं आ सकते, इसलिए आपकी बुकिंग का समय बदल गया है।\n\nकाम: {service}\n"
               "पुराना समय: {old_when}\nनया समय: {when}\nJob ID: {job_id}\n\n"
               "नया समय ठीक न हो तो कोई और समय बताइए, या यहीं रद्द कीजिए।",
    },
}


def _customer_text(kind: str, worker: dict, event: dict, old_start: str = "") -> str:
    lang = language.of_customer(storage.get("customers", event["phone"]))
    return _TEXTS[lang][kind].format(
        worker=worker["name"], service=event["service"], job_id=event["id"], when=bookings.when(event["start"], lang),
        old_when=bookings.when(old_start, lang) if old_start else "")


def name_of(event: dict) -> str:
    return (storage.get("customers", event["phone"]) or {}).get("name") or "Customer"


def _job_text(event: dict) -> str:
    work, time = workers.say("Velai", "Work"), workers.say("Neram", "Time")
    return (f"{event['id']}\nCustomer: {name_of(event)}\n{work}: {event['service']}\n{time}: {bookings.when(event['start'])}\n"
            f"Address: {event['address']}")


def open_job(job_id: str, now: datetime | None = None) -> dict | None:
    """The booking when it is still to come, otherwise None."""
    event = storage.get("calendar", job_id.strip().upper())
    if (not event or event["status"] != "booked" or datetime.fromisoformat(event["start"]) <= (now or datetime.now(workers.tz()))
            or storage.get("work_records", event["id"])):
        return None
    return event


def to_come(now: datetime | None = None, day: date | None = None) -> list[dict]:
    """Bookings that can still be moved or cancelled, earliest first. day: only those of this day."""
    now = now or datetime.now(workers.tz())
    done = {r["job_id"] for r in storage.all_docs("work_records")}
    jobs = [e for e in storage.all_docs("calendar") if e["status"] == "booked" and datetime.fromisoformat(e["start"]) > now
            and e["id"] not in done and (day is None or e["date"] == day.isoformat())]
    return sorted(jobs, key=lambda e: datetime.fromisoformat(e["start"]))


# --- Changing a booking --------------------------------------------------------------------------------------------

def _change(event: dict, changes: dict, notice: str) -> bool:
    """False when the booking changed since it was read."""
    pending = event.get("customer_notice")
    return storage.change_if(
        "calendar", event["id"], {"status": "booked", "start": event["start"], "customer_notice": pending},
        {**changes, "customer_notice": f"{pending}\n\n{notice}" if pending else notice}, remove=reminders.FLAGS)


def _agreed_text(kind: str, worker: dict, event: dict, old_start: str = "") -> str:
    """The customer asked for this change, and the worker said yes."""
    return bookings.text(kind, language.of_customer(storage.get("customers", event["phone"])), worker["name"], event, old_start)


def reject(worker: dict, event: dict, now: datetime | None = None, asked: bool = False) -> bool:
    """asked: the customer wanted to cancel."""
    now = now or datetime.now(workers.tz())
    changes = {"status": "cancelled", "cancelled_at": now.isoformat(timespec="seconds"), **({} if asked else {"cancelled_by": "worker"})}
    return _change(event, changes, _agreed_text(bookings.CANCELLED, worker, event) if asked else _customer_text(REJECTED, worker, event))


def _length(event: dict) -> timedelta:
    return datetime.fromisoformat(event["end"]) - datetime.fromisoformat(event["start"])


def next_free(worker: dict, event: dict) -> tuple[str, str] | None:
    """(date, time) on the first later day with room: the same time when it is free, otherwise the nearest one."""
    old = datetime.fromisoformat(event["start"])
    wish = old.hour * 60 + old.minute
    for n in range(1, DAYS_AHEAD + 1):
        day = (old.date() + timedelta(days=n)).isoformat()
        slots = calendar_tool.free_slots(worker, day, _length(event).total_seconds() / 3600, event["id"])["slots"]
        if slots:
            return day, min(slots, key=lambda s: abs(int(s[:2]) * 60 + int(s[3:]) - wish))
    return None


def move(worker: dict, event: dict, date_str: str, start_hm: str, now: datetime | None = None, asked: bool = False) -> dict | None:
    """The booking as it is now, or None when the time is taken or the booking changed since it was read.
    asked: the customer wanted this time."""
    now = now or datetime.now(workers.tz())
    with calendar_tool.lock:  # as in bookings.move()
        length = _length(event)
        if not calendar_tool.take(worker, date_str, start_hm, length.total_seconds() / 3600, event["id"], moving=True)[0]:
            return None
        start = datetime.strptime(f"{date_str} {start_hm}", "%Y-%m-%d %H:%M").replace(tzinfo=workers.tz())
        changes = {"date": date_str, "start": start.isoformat(), "end": (start + length).isoformat(),
                   "moved_at": now.isoformat(timespec="seconds"), **({} if asked else {"moved_by": "worker"})}
        moved = {**event, **changes}
        changed = False
        try:
            changed = _change(event, changes, _agreed_text(bookings.MOVED, worker, moved, event["start"]) if asked
                              else _customer_text(MOVED, worker, moved, event["start"]))
        finally:
            calendar_tool.give_back(event["id"], event["start"] if changed else changes["start"])
        return moved if changed else None


def move_day(worker: dict, day: date, now: datetime | None = None) -> tuple[list[tuple[dict, dict]], list[dict]]:
    """Move every booking of a leave day: ([(old, new)], [those that are still booked on the day])."""
    moved, left = [], []
    for event in to_come(now, day):
        new = None
        try:
            for _ in range(3):  # somebody may book the time at the same moment
                found = next_free(worker, event)
                new = found and move(worker, event, *found, now)
                if new or not found:
                    break
                event = open_job(event["id"], now)
                if not event or event["date"] != day.isoformat():  # the customer was faster
                    break
        except Exception as e:  # the other customers must still hear it
            print("Moving failed:", type(e).__name__)
        if new:
            moved.append((event, new))
        elif event and event["date"] == day.isoformat():
            left.append(event)
    return moved, left


def moved_text(moved: list[tuple[dict, dict]], left: list[dict]) -> str:
    """For the worker, after move_day()."""
    parts = []
    if moved:
        new_time = workers.say("Pudhu neram", "New time")
        parts.append(workers.say(f"🔁 {len(moved)} booking maathitten, customers-ku solren:\n\n", f"🔁 Bookings moved: {len(moved)}. I am telling the customers:\n\n") + "\n\n".join(
            f"{new['id']} - {name_of(new)[:30]}, {new['service'][:60]}\n{new_time}: {bookings.when(new['start'])}" for _, new in moved))
    if left:
        parts.append(workers.say("⚠️ Idha maatha mudiyala, innum booked-aa irukku. Neenga customer-kitta pesunga, illa /reject use pannunga:\n\n",
                                 "⚠️ I could not move these, they are still booked. Please talk to the customer, or use /reject:\n\n") + "\n".join(
            f"• {e['id']} - {name_of(e)[:30]}, {e['service'][:60]}" for e in left))
    return "\n\n".join(parts)


# --- The worker's buttons ------------------------------------------------------------------------------------------

def button(event: dict, label: str = "") -> dict:
    return {"text": label or workers.say("❌ Vara mudiyaadhu", "❌ I cannot come"), "callback_data": f"{ASK}:{event['id']}"}


def keyboard(events: list[dict]) -> str:
    """One button for each job. '' without jobs."""
    if not events:
        return ""
    return json.dumps({"inline_keyboard": [
        [button(e) if len(events) == 1 else button(e, workers.say(f"❌ {e['id']} vara mudiyaadhu", f"❌ I cannot come: {e['id']}"))] for e in events]})


def _short(start: str) -> str:
    """'2027-01-05T10:00:00+05:30' -> '2701051000'"""
    return datetime.fromisoformat(start).strftime(_SHORT)


def _question(worker: dict, event: dict) -> tuple[str, str]:
    start = _short(event["start"])
    rows, found = [], next_free(worker, event)
    if found:
        new = f"{found[0]}T{found[1]}"
        rows.append([{"text": workers.say(f"🔁 {bookings.when(new)}-ku maathu", f"🔁 Move to {bookings.when(new)}"), "callback_data": f"{MOVE}:{event['id']}:{start}:{_short(new)}"}])
    rows += [[{"text": workers.say("❌ Booking cancel pannu", "❌ Cancel the booking"), "callback_data": f"{CANCEL}:{event['id']}:{start}"}],
             [{"text": workers.say("👍 Illa, naan varen", "👍 No, I will come"), "callback_data": f"{KEEP}:{event['id']}:{start}"}]]
    return (workers.say(f"Indha job-ku vara mudiyaadha?\n\n{_job_text(event)}\n\nEnna pannalaam? Neenga tap pannadhum customer-ku naan solliduven.",
                        f"You cannot come to this job?\n\n{_job_text(event)}\n\nWhat should I do? When you tap, I tell the customer."),
            json.dumps({"inline_keyboard": rows}))


def handle_command(call, chat_id, text: str, worker: dict) -> None:
    """/reject JOB-XXXX, or only /reject for a list. The caller checks the account."""
    parts = text.split()
    if len(parts) > 1:
        event = open_job(parts[1])
        if event:
            question, buttons = _question(worker, event)
            call("sendMessage", chat_id=chat_id, text=question, reply_markup=buttons)
            return
        call("sendMessage", chat_id=chat_id, text=f"{parts[1].upper()[:20]}: " + workers.say("varapora booking-la idhu illa.", "this is no upcoming booking."))
        return
    jobs = to_come()[:10]
    if not jobs:
        call("sendMessage", chat_id=chat_id, text=workers.say("Varapora booking edhuvum illa.", "You have no upcoming bookings."))
        return
    lines = "\n".join(f"• {e['id']} - {bookings.when(e['start'])}, {name_of(e)[:30]}, {e['service'][:60]}" for e in jobs)
    call("sendMessage", chat_id=chat_id, text=workers.say("Endha job-ku vara mudiyaadhu?", "Which job can you not come to?") + f"\n\n{lines}", reply_markup=keyboard(jobs))


def is_tap(query: dict) -> bool:
    return (query.get("data") or "").partition(":")[0] in (ASK, MOVE, CANCEL, KEEP)


def handle_tap(call, query: dict, allowed: bool, worker: dict) -> None:
    """allowed: the worker's own account tapped it."""
    message = query.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    note, new_text, question, buttons = workers.say("Worker mattum dhaan idha panna mudiyum.", "Only the worker can do this."), "", "", ""
    if allowed:
        try:
            action, _, rest = query["data"].partition(":")
            job_id, _, times = rest.partition(":")
            if action == ASK:
                event = open_job(job_id)
                note = "" if event else workers.say("Indha booking ippo illa: mudinjiduchu, illa munnadiye cancel aagiduchu.", "This booking is over or was cancelled.")
                if event:
                    question, buttons = _question(worker, event)
            else:
                note, new_text = _act(worker, action, job_id, *times.partition(":")[::2])
        except Exception as e:  # e.g. database not reachable: the buttons stay, so they can tap again
            print("Worker's change failed:", type(e).__name__)
            note, new_text, question = workers.say("Oru chinna problem. Konjam neram kazhichu thirumba tap pannunga.", "A small problem. Please tap again in a moment."), "", ""
    try:
        call("answerCallbackQuery", callback_query_id=query["id"], text=note)
    except Exception as e:  # Telegram refuses this for an old tap
        print("answerCallbackQuery failed:", type(e).__name__)
    if question:
        call("sendMessage", chat_id=chat_id, text=question, reply_markup=buttons)
    if new_text:
        call("editMessageText", chat_id=chat_id, message_id=message.get("message_id"), text=new_text)


def _act(worker: dict, action: str, job_id: str, start: str, new: str) -> tuple[str, str]:
    """Returns (short note, new text for the question)."""
    event = open_job(job_id)
    if not event or _short(event["start"]) != start:
        return workers.say("Edhuvum maathala.", "Nothing was changed."), workers.say(
            f"{job_id}: indha booking idhukkulla maariduchu, so edhuvum maathala. /reject nu anuppunga, ippo irukkura list varum.",
            f"{job_id}: this booking has changed in the meantime, so nothing was changed. Send /reject for the current list.")
    if action == KEEP:
        return workers.say("Seri.", "OK."), workers.say("👍 Seri, edhuvum maathala.", "👍 OK, nothing was changed.") + f"\n\n{_job_text(event)}"
    if action == CANCEL:
        if reject(worker, event):
            return workers.say("Cancel pannitten.", "Cancelled."), workers.say("❌ Cancel pannitten, customer-ku solren.", "❌ Cancelled, I am telling the customer.") + f"\n\n{_job_text(event)}"
    else:
        to = datetime.strptime(new, _SHORT)
        moved = move(worker, event, to.strftime("%Y-%m-%d"), to.strftime("%H:%M"))
        if moved:
            return workers.say("Maathitten.", "Moved."), workers.say("🔁 Maathitten, customer-ku solren.", "🔁 Moved, I am telling the customer.") + f"\n\n{_job_text(moved)}"
    return workers.say("Maatha mudiyala.", "Not possible."), workers.say(
        f"{job_id}: andha neram ippo free illa, illa booking maariduchu. Edhuvum maathala. Thirumba /reject {job_id} nu anuppunga.",
        f"{job_id}: that time is not free any more, or the booking has changed. Nothing was changed. Please send /reject {job_id} again.")


# --- Telling the customer ------------------------------------------------------------------------------------------

def _put_back(job_id: str, notice: str) -> None:
    for _ in range(3):
        newer = (storage.get("calendar", job_id) or {}).get("customer_notice")
        if storage.change_if("calendar", job_id, {"customer_notice": newer},
                             {"customer_notice": f"{notice}\n\n{newer}" if newer else notice}):
            return


def _remember(customer: str, text: str) -> None:
    """In the chat, so the AI knows what "the new time" means."""
    with customer_lock(customer):
        record = storage.get("customers", customer)
        if record:
            CustomerMemory.add_turn(record, "assistant", text)
            storage.update("customers", record)


def send_customer_notices(call, worker_chat_id: str) -> int:
    """Tell customers what the worker changed. The worker hears it when a message cannot arrive."""
    sent = 0
    for event in storage.all_docs("calendar"):
        notice = event.get("customer_notice")
        # Taking it off first, as in approvals.send_notices()
        if not notice or not storage.change_if("calendar", event["id"], {"customer_notice": notice}, {}, ["customer_notice"]):
            continue
        try:
            channels.deliver(lambda chat_id, text: call("sendMessage", chat_id=chat_id, text=text), event["phone"], notice)
        except Exception as e:
            print("Customer notice failed:", event["id"], type(e).__name__)
            if not channels.cannot_deliver(e):
                _put_back(event["id"], notice)
            elif worker_chat_id:
                try:
                    call("sendMessage", chat_id=worker_chat_id,
                         text=workers.say("⚠️ Customer-ku message poga mudiyala. Neenga neradiya sollunga:", "⚠️ My message did not reach the customer. Please tell them yourself:") + f"\n\n{_job_text(event)}")
                except Exception as e2:
                    print("Worker notice failed:", event["id"], type(e2).__name__)
            continue
        sent += 1
        try:
            _remember(event["phone"], notice)
        except Exception as e:  # the customer already has the message
            print("Saving the notice in the chat failed:", type(e).__name__)
    return sent
