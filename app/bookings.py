"""Cancel or move a customer's own booking, and the messages about it.

The customer is told "cancelled" or "moved" only with text from this file, after the calendar was really changed.
One atomic write changes the booking, clears its reminders and leaves a notice for the worker (worker_notice),
which approvals.send_notices() delivers and retries.
"""
import re
from datetime import datetime, timedelta

from . import calendar_tool, language, reminders, same_person, storage, workers

# data/knowledge/policies.md: free of charge up to 2 hours before the slot. Later than that the worker decides
NOTICE = timedelta(hours=2)

BOOKED, CANCELLED, MOVED = "booked", "cancelled", "moved"
ALREADY_CANCELLED, TOO_LATE, NOT_FOUND = "already_cancelled", "too_late", "not_found"
SLOT_NOT_FREE, SAME_TIME = "slot_not_free", "same_time"
WAITING, REFUSED = "waiting", "refused"  # the worker was asked, see asked_text()

_TEXTS = {
    language.TANGLISH: {
        "list": "Unga varapora bookings:\n{jobs}",
        "no_bookings": "Ungalukku varapora booking edhuvum illa.",
        "all_header": "Unga ella bookings-um paathen:",
        "all_cancelled": "✅ {job}: cancel aagiduchu.",
        "all_too_late": "⚠️ {job}: 2 hours-kum kammiya irukku, so innum booked-aa dhaan irukku. {worker}-kitta solren, avar mudivu pannuvaar.",
        "all_failed": "❌ {job}: cancel panna mudiyala, innum booked-aa irukkalaam. Thirumba try pannunga.",
        BOOKED: "✅ Unga booking confirm aagiduchu.\n\nVelai: {service}\nNeram: {when}\nAddress: {address}{price}\nJob ID: {job_id}",
        CANCELLED: "✅ Unga booking cancel aagiduchu.\n\nVelai: {service}\nNeram: {when}\nJob ID: {job_id}\n\n"
                   "Thirumba book pannanumna sollunga.",
        MOVED: "✅ Unga booking maathiyachu.\n\nVelai: {service}\nPazhaya neram: {old_when}\nPudhu neram: {when}\n"
               "Job ID: {job_id}",
        ALREADY_CANCELLED: "{job_id} munnadiye cancel aagiduchu.",
        TOO_LATE: "Booking-ku 2 hours-kum kammiya irukku, so ennaala maatha mudiyaadhu. {job_id} ({when}) innum "
                  "booked-aa dhaan irukku. {worker}-kitta solren, avar mudivu pannuvaar. Badhil indha chat-la varum.",
        "status": "Ippo booking-la endha maatramum pannala. Unga bookings:\n{jobs}\n\n"
                  "Edha cancel pannanum illa maathanum nu sollunga.",
        "none": "Ippo booking-la endha maatramum pannala. Ungalukku varapora booking edhuvum illa.",
    },
    language.ENGLISH: {
        "list": "Your upcoming bookings:\n{jobs}",
        "no_bookings": "You have no upcoming bookings.",
        "all_header": "I went through all your bookings:",
        "all_cancelled": "✅ {job}: cancelled.",
        "all_too_late": "⚠️ {job}: less than 2 hours away, so it is still booked. I am passing your request to {worker}, who will decide.",
        "all_failed": "❌ {job}: I could not cancel it, so it may still be booked. Please try again.",
        BOOKED: "✅ Your booking is confirmed.\n\nWork: {service}\nTime: {when}\nAddress: {address}{price}\nJob ID: {job_id}",
        CANCELLED: "✅ Your booking is cancelled.\n\nWork: {service}\nTime: {when}\nJob ID: {job_id}\n\n"
                   "Tell me if you want to book again.",
        MOVED: "✅ Your booking is moved.\n\nWork: {service}\nOld time: {old_when}\nNew time: {when}\nJob ID: {job_id}",
        ALREADY_CANCELLED: "{job_id} was already cancelled.",
        TOO_LATE: "Your booking is less than 2 hours away, so I cannot change it myself. {job_id} ({when}) is still "
                  "booked. I am passing your request to {worker}, who will decide. The answer will come in this chat.",
        "status": "I have not changed any booking just now. Your bookings:\n{jobs}\n\n"
                  "Tell me which one to cancel or move.",
        "none": "I have not changed any booking just now. You have no upcoming bookings.",
    },
    language.TAMIL: {
        "list": "உங்கள் வரவிருக்கும் புக்கிங்குகள்:\n{jobs}",
        "no_bookings": "உங்களுக்கு வரவிருக்கும் புக்கிங் எதுவும் இல்லை.",
        "all_header": "உங்கள் எல்லா புக்கிங்குகளையும் பார்த்தேன்:",
        "all_cancelled": "✅ {job}: ரத்து செய்யப்பட்டது.",
        "all_too_late": "⚠️ {job}: 2 மணி நேரத்திற்கும் குறைவாக உள்ளதால் இன்னும் புக்கிங்கில்தான் உள்ளது. {worker} அவர்களிடம் சொல்கிறேன், அவர் முடிவு செய்வார்.",
        "all_failed": "❌ {job}: ரத்து செய்ய முடியவில்லை, இன்னும் புக்கிங்கில் இருக்கலாம். மீண்டும் முயற்சி செய்யுங்கள்.",
        BOOKED: "✅ உங்கள் புக்கிங் உறுதி செய்யப்பட்டது.\n\nவேலை: {service}\nநேரம்: {when}\nமுகவரி: {address}{price}\nJob ID: {job_id}",
        CANCELLED: "✅ உங்கள் புக்கிங் ரத்து செய்யப்பட்டது.\n\nவேலை: {service}\nநேரம்: {when}\nJob ID: {job_id}\n\n"
                   "மீண்டும் புக் செய்ய வேண்டுமென்றால் சொல்லுங்கள்.",
        MOVED: "✅ உங்கள் புக்கிங் மாற்றப்பட்டது.\n\nவேலை: {service}\nபழைய நேரம்: {old_when}\nபுதிய நேரம்: {when}\n"
               "Job ID: {job_id}",
        ALREADY_CANCELLED: "{job_id} ஏற்கனவே ரத்து செய்யப்பட்டுவிட்டது.",
        TOO_LATE: "புக்கிங்கிற்கு 2 மணி நேரத்திற்கும் குறைவாக உள்ளதால் என்னால் மாற்ற முடியாது. {job_id} ({when}) இன்னும் "
                  "புக்கிங்கில்தான் உள்ளது. {worker} அவர்களிடம் சொல்கிறேன், அவர் முடிவு செய்வார். பதில் இந்த சாட்டில் வரும்.",
        "status": "இப்போது எந்த புக்கிங்கையும் மாற்றவில்லை. உங்கள் புக்கிங்குகள்:\n{jobs}\n\n"
                  "எதை ரத்து செய்ய அல்லது மாற்ற வேண்டும் என்று சொல்லுங்கள்.",
        "none": "இப்போது எந்த புக்கிங்கையும் மாற்றவில்லை. உங்களுக்கு வரவிருக்கும் புக்கிங் எதுவும் இல்லை.",
    },
    language.HINDI: {
        "list": "आपकी आने वाली बुकिंग:\n{jobs}",
        "no_bookings": "आपकी कोई आने वाली बुकिंग नहीं है।",
        "all_header": "मैंने आपकी सभी बुकिंग देखीं:",
        "all_cancelled": "✅ {job}: रद्द हो गई।",
        "all_too_late": "⚠️ {job}: 2 घंटे से कम समय बचा है, इसलिए अभी भी बुक है। मैं आपकी बात {worker} तक पहुँचा रहा हूँ, फ़ैसला वही करेंगे।",
        "all_failed": "❌ {job}: रद्द नहीं हो सकी, शायद अभी भी बुक है। कृपया फिर से कोशिश कीजिए।",
        BOOKED: "✅ आपकी बुकिंग पक्की हो गई है।\n\nकाम: {service}\nसमय: {when}\nपता: {address}{price}\nJob ID: {job_id}",
        CANCELLED: "✅ आपकी बुकिंग रद्द हो गई है।\n\nकाम: {service}\nसमय: {when}\nJob ID: {job_id}\n\n"
                   "फिर से बुक करना हो तो बताइए।",
        MOVED: "✅ आपकी बुकिंग का समय बदल गया है।\n\nकाम: {service}\nपुराना समय: {old_when}\nनया समय: {when}\n"
               "Job ID: {job_id}",
        ALREADY_CANCELLED: "{job_id} पहले ही रद्द हो चुकी है।",
        TOO_LATE: "आपकी बुकिंग में 2 घंटे से कम समय बचा है, इसलिए मैं इसे नहीं बदल सकता। {job_id} ({when}) अभी भी "
                  "बुक है। मैं आपकी बात {worker} तक पहुँचा रहा हूँ, फ़ैसला वही करेंगे। जवाब इसी चैट में आएगा।",
        "status": "मैंने अभी कोई बुकिंग नहीं बदली है। आपकी बुकिंग:\n{jobs}\n\n"
                  "किसे रद्द करना या बदलना है, बताइए।",
        "none": "मैंने अभी कोई बुकिंग नहीं बदली है। आपकी कोई आने वाली बुकिंग नहीं है।",
    },
}


# A change less than 2 hours before the booking: the worker answers with one tap, see approvals.py
_ASKED = {
    language.TANGLISH: {
        WAITING: "{job} pathi {worker}-kitta munnadiye ketturukken, innum badhil varala. Badhil indha chat-la varum. Adhu varaikkum booking appadiye irukku.",
        REFUSED: "❌ Sorry, {worker}-aala idha maatha mudiyala. Unga booking appadiye irukku:\n\n{job}",
        SLOT_NOT_FREE: "{worker} OK sollitaaru, aana {wish} ippo free-a illa. Unga booking appadiye irukku:\n\n{job}\n\nVera endha naal illa neram venum?",
    },
    language.ENGLISH: {
        WAITING: "I have already asked {worker} about {job}, and there is no answer yet. It will come in this chat. Until then it is still booked.",
        REFUSED: "❌ Sorry, {worker} cannot change this. Your booking stays as it is:\n\n{job}",
        SLOT_NOT_FREE: "{worker} said OK, but {wish} is not free any more. Your booking stays as it is:\n\n{job}\n\nWhich other day or time suits you?",
    },
    language.TAMIL: {
        WAITING: "{job} பற்றி {worker} அவர்களிடம் ஏற்கனவே கேட்டுவிட்டேன், இன்னும் பதில் வரவில்லை. பதில் இந்த சாட்டில் வரும். அதுவரை புக்கிங் அப்படியே இருக்கும்.",
        REFUSED: "❌ மன்னிக்கவும், {worker} இதை மாற்ற முடியாது. உங்கள் புக்கிங் அப்படியே உள்ளது:\n\n{job}",
        SLOT_NOT_FREE: "{worker} சரி சொல்லிவிட்டார், ஆனால் {wish} இப்போது காலியாக இல்லை. உங்கள் புக்கிங் அப்படியே உள்ளது:\n\n{job}\n\nவேறு எந்த நாள் அல்லது நேரம் வேண்டும்?",
    },
    language.HINDI: {
        WAITING: "{job} के बारे में मैंने {worker} से पहले ही पूछ लिया है, अभी जवाब नहीं आया है। जवाब इसी चैट में आएगा। तब तक बुकिंग वैसी ही रहेगी।",
        REFUSED: "❌ माफ़ कीजिए, {worker} इसे नहीं बदल सकते। आपकी बुकिंग वैसी ही है:\n\n{job}",
        SLOT_NOT_FREE: "{worker} ने OK कहा है, लेकिन {wish} अब खाली नहीं है। आपकी बुकिंग वैसी ही है:\n\n{job}\n\nकौन सा दूसरा दिन या समय ठीक रहेगा?",
    },
}


_PRICE = {  # with and without a known total
    language.TANGLISH: ("Ennikkai: {items}\nMotha labour: {total} (parts extra)",
                       "Ennikkai: {items}\nLabour price neradiya paathu sollapadum."),
    language.ENGLISH: ("Quantity: {items}\nTotal labour: {total} (parts extra)",
                       "Quantity: {items}\nThe labour price is confirmed on site."),
    language.TAMIL: ("எண்ணிக்கை: {items}\nமொத்த கூலி: {total} (பொருட்கள் தனி)",
                       "எண்ணிக்கை: {items}\nகூலி நேரில் பார்த்த பிறகு உறுதி செய்யப்படும்."),
    language.HINDI: ("संख्या: {items}\nकुल मज़दूरी: {total} (सामान अलग)",
                       "संख्या: {items}\nमज़दूरी जगह देखकर तय होगी।"),
}


_TICKET = {  # quantity, price with and without a known total
    language.TANGLISH: ("Ennikkai: {n}", "Motha vilai: {total} (labour mattum, parts extra)",
                       "Labour price neradiya paathu sollapadum."),
    language.ENGLISH: ("Quantity: {n}", "Total: {total} (labour only, parts extra)",
                       "The labour price is confirmed on site."),
    language.TAMIL: ("எண்ணிக்கை: {n}", "மொத்தம்: {total} (கூலி மட்டும், பொருட்கள் தனி)",
                       "கூலி நேரில் பார்த்த பிறகு உறுதி செய்யப்படும்."),
    language.HINDI: ("संख्या: {n}", "कुल: {total} (सिर्फ़ मज़दूरी, सामान अलग)",
                       "मज़दूरी जगह देखकर तय होगी।"),
}


def _without_note(text: str) -> str:
    return text.replace(" (labour only)", "")  # part of some names on the rate card


def _ticket(event: dict, lang: str) -> tuple[str, str]:
    """(work, lines for quantity and price): everything once. Several kinds of work have their quantities in the first."""
    quantity, known, unknown = _TICKET[lang]
    items = event.get("items") or []
    work = _without_note(event["service"])
    if not items:  # from before quantities were kept
        return work, ""
    price = unknown if event["labour_total"] is None else known.format(total=workers.money(event["labour_total"]))
    if len(items) == 1:
        named = items[0].get("service_key") != "other"  # the name on the rate card, or else what the customer called it
        return (_without_note(items[0]["item"]) if named else re.sub(r"\s*[x×]\s*\d+$", "", work)), f"\n{quantity.format(n=items[0]['qty'])}\n{price}"
    counts = ", ".join(f"{_without_note(i['item'])} x{i['qty']}" for i in items)
    if any(i.get("service_key") == "other" for i in items):
        return work, f"\n{quantity.format(n=counts)}\n{price}"
    return counts, f"\n{price}"


def price_text(quote: dict | None, lang: str) -> str:
    """'Quantity: 2 x Ceiling fan installation / Total labour: Rs. 700'. '' for a booking from before prices were kept."""
    if not (quote or {}).get("items"):
        return ""
    items = ", ".join(f"{i['qty']} x {i['item']}" for i in quote["items"])
    known, unknown = _PRICE[lang]
    return unknown.format(items=items) if quote["labour_total"] is None else known.format(items=items, total=workers.money(quote["labour_total"]))


def when(start: str, lang: str = language.ENGLISH) -> str:
    """'2027-01-05T11:00:00+05:30' -> 'Tuesday 5 January, 11:00 AM'"""
    t = datetime.fromisoformat(start)
    return f"{language.day_text(t, lang)}, {t.strftime('%I:%M %p').lstrip('0')}"


def text(kind: str, lang: str, worker_name: str, event: dict, old_start: str = "") -> str:
    work, price = _ticket(event, lang) if kind == BOOKED else (_without_note(event["service"]), "")
    return _TEXTS[lang][kind].format(worker=worker_name, price=price, job_id=event["id"], service=work, address=event["address"],
                                     when=when(event["start"], lang), old_when=when(old_start, lang) if old_start else "")


def asked_text(kind: str, lang: str, worker_name: str, event: dict, wish: str = "") -> str:
    """WAITING, REFUSED or SLOT_NOT_FREE, for a change that the worker was asked about. wish: the new start, if there is one."""
    return _ASKED[lang][kind].format(worker=worker_name, job=line(event, lang), wish=when(wish, lang) if wish else "")


def upcoming(phone: str, now: datetime | None = None) -> list[dict]:
    """Booked, not started yet, and not closed with /done. Only these may be shown as bookings or changed."""
    now = now or datetime.now(workers.tz())
    done = {r["job_id"] for r in storage.all_docs("work_records")}
    mine = same_person.ids(phone)  # also what they booked on another channel
    events = [e for e in storage.all_docs("calendar") if e.get("phone") in mine and e.get("status") == "booked"
              and datetime.fromisoformat(e["start"]) > now and e["id"] not in done]
    return sorted(events, key=lambda e: datetime.fromisoformat(e["start"]))


def _find(phone: str, job_id: str, now: datetime) -> tuple[str, dict | None]:
    """('', event) when it may be changed, otherwise (reason, event or None).
    Another customer's booking gives the same answer as one that does not exist."""
    job_id = (job_id or "").strip().upper()
    if not job_id:
        mine = upcoming(phone, now)
        if len(mine) != 1:
            return NOT_FOUND, None
        job_id = mine[0]["id"]
    event = storage.get("calendar", job_id)
    if not event or event.get("phone") not in same_person.ids(phone):
        return NOT_FOUND, None
    if event["status"] == "cancelled":
        return ALREADY_CANCELLED, event
    start = datetime.fromisoformat(event["start"])
    if event["status"] != "booked" or start <= now or storage.get("work_records", job_id):
        return NOT_FOUND, None  # started or finished
    return (TOO_LATE if start - now < NOTICE else ""), event


def _change(event: dict, changes: dict, notice: str) -> bool:
    """False when the booking or its notice changed since it was read."""
    pending = event.get("worker_notice")
    return storage.change_if(
        "calendar", event["id"],
        {"phone": event["phone"], "status": "booked", "start": event["start"], "worker_notice": pending},
        {**changes, "worker_notice": f"{pending}\n\n{notice}" if pending else notice},
        # What the worker changed before is in this answer too
        remove=[*reminders.FLAGS, "customer_notice"])


def _notice(title: str, event: dict, name: str, times: str, reason: str) -> str:
    lines = [title, "", f"Customer: {name or 'Customer'}", f"{workers.say('Velai', 'Work')}: {event['service']}", times,
             f"Address: {event['address']}", f"Job ID: {event['id']}"]
    if reason:
        lines.append(f"Reason: {reason[:300]}")
    return "\n".join(lines)


def cancel(phone: str, job_id: str = "", name: str = "", reason: str = "", now: datetime | None = None) -> dict:
    """{'result': one of the constants above, 'event': the booking as it is now or None}"""
    now = now or datetime.now(workers.tz())
    for _ in range(3):  # again only when something else changed the booking at the same moment
        problem, event = _find(phone, job_id, now)
        if problem:
            return {"result": problem, "event": event}
        changes = {"status": "cancelled", "cancelled_at": now.isoformat(timespec="seconds")}
        notice = _notice("❌ BOOKING CANCELLED", event, name, workers.say(f"Neram: {when(event['start'])} (ippo free)", f"Time: {when(event['start'])} (free now)"), reason)
        if _change(event, changes, notice):
            return {"result": CANCELLED, "event": {**event, **changes}}
    raise RuntimeError("booking keeps changing")


def move(worker: dict, phone: str, date_str: str, start_hm: str, job_id: str = "", name: str = "", reason: str = "",
         now: datetime | None = None) -> dict:
    """Like cancel(). 'old_start' is added when it moved, and 'free' (from free_slots) when the new time is not free."""
    now = now or datetime.now(workers.tz())
    with calendar_tool.lock:  # nobody can book the new time between the check and the change
        for _ in range(3):
            problem, event = _find(phone, job_id, now)
            if problem and problem != TOO_LATE:
                return {"result": problem, "event": event}
            old = datetime.fromisoformat(event["start"])
            length = datetime.fromisoformat(event["end"]) - old
            if (old.strftime("%Y-%m-%d"), old.strftime("%H:%M")) == (date_str, start_hm):
                return {"result": SAME_TIME, "event": event}
            if problem:  # the worker is asked only about a time that is free
                free = calendar_tool.free_slots(worker, date_str, length.total_seconds() / 3600, event["id"])
                return {"result": TOO_LATE if start_hm in free.get("slots", []) else SLOT_NOT_FREE, "event": event, "free": free}
            taken, free = calendar_tool.take(worker, date_str, start_hm, length.total_seconds() / 3600, event["id"], moving=True)
            if not taken:
                return {"result": SLOT_NOT_FREE, "event": event, "free": free}
            start = datetime.strptime(f"{date_str} {start_hm}", "%Y-%m-%d %H:%M").replace(tzinfo=workers.tz())
            changes = {"date": date_str, "start": start.isoformat(), "end": (start + length).isoformat(),
                       "moved_at": now.isoformat(timespec="seconds")}
            notice = _notice("🔁 BOOKING MOVED", event, name, workers.say(
                f"Pazhaya neram: {when(event['start'])} (ippo free)\nPudhu neram: {when(changes['start'])}",
                f"Old time: {when(event['start'])} (free now)\nNew time: {when(changes['start'])}"), reason)
            changed = _change(event, changes, notice)
            calendar_tool.give_back(event["id"], event["start"] if changed else changes["start"])
            if changed:
                return {"result": MOVED, "event": {**event, **changes}, "old_start": event["start"]}
    raise RuntimeError("booking keeps changing")


def sync_jobs(record: dict) -> None:
    """Make the jobs in the customer's memory match the calendar, which is what really counts."""
    jobs, mine = {j["job_id"]: j for j in record["jobs"]}, same_person.ids_of(record)
    for e in storage.all_docs("calendar"):
        if e.get("phone") not in mine:
            continue
        if e["id"] not in jobs:
            jobs[e["id"]] = {"job_id": e["id"], "service": e["service"], "address": e["address"]}
            record["jobs"].append(jobs[e["id"]])
        update_job(jobs[e["id"]], e)


def update_job(job: dict, event: dict) -> None:
    job.update(date=event["date"], time=datetime.fromisoformat(event["start"]).strftime("%H:%M"), status=event["status"])


# --- Replies written by the AI model -------------------------------------------------------------------------------

_DONE = (r"(?:pann?i(?:t+(?:en|ean|om|aen|aar|aaru|aanga)|yachu|yaachu)|pann?(?:achu|aachu)|pann?id(?:a)?r+(?:en|om)"
         r"|a+(?:gi|yi)(?:d|t)+(?:u|i)?ch+u|a+ch+u|a+yach+u|sei(?:thu|dhu)\w*)")
# Hindi: "(रद्द) कर दी", "हो गई", "की गई", but not "कर दीजिए" (please do) or "कर दूँ?" (shall I?)
_HI_DONE = (r"(?:कर\s*(?:दी|दिया|दिए|दूँगा|दूंगा|दूँगी|दूंगी|देता|देती)|हो\s*(?:गई|गयी|गया|गए|चुकी|चुका)|की\s*(?:गई|गयी)"
            r"|किया\s*गया|कर\s*(?:चुका|चुकी))(?![\u0900-\u097F])")
_HINGLISH_DONE = r"(?:kar\s+(?:di|diya|dunga|doonga|deta)|ho\s+(?:gayi|gai|gaya|chuki|chuka)|ki\s+(?:gayi|gai)|kiya\s+gaya)\b"
_CANCEL_CLAIM = re.compile(rf"\bcancel[\s-]+{_DONE}|ரத்து\s*(?:செய்யப்பட்ட|செய்து\s*விட்ட|செய்துட்ட|செய்தாச்சு|ஆகிவிட்ட|ஆகிடுச்சு|ஆயிடுச்சு)"
                           r"|கேன்சல்\s*(?:செய்யப்பட்ட|செய்து\s*விட்ட|செய்துட்ட|பண்ணிட்ட|பண்ணியாச்சு|ஆகிவிட்ட|ஆகிடுச்சு|ஆயிடுச்சு|ஆச்சு)"
                           rf"|(?:रद्द|कैंसिल|कैंसल)\s*{_HI_DONE}|\b(?:cancel|radd)\s+{_HINGLISH_DONE}",
                           re.IGNORECASE)
_MOVE_CLAIM = re.compile(rf"\breschedule[\s-]+{_DONE}|\bma+t+hi(?:t+(?:en|ean|om|aen)|yachu|yaachu|d(?:u|i)ch+u)\b"
                         r"|மாற்றி\s*விட்ட|மாற்றப்பட்ட|மாத்திட்ட|மாத்தியாச்சு"
                         rf"|(?:शिफ्ट|शिफ़्ट|रीशेड्यूल|रिशेड्यूल)\s*{_HI_DONE}|\b(?:reschedule|shift)\s+{_HINGLISH_DONE}"
                         r"|बदल\s*(?:दी|दिया|गई|गयी|गया|दूँगा|दूंगा)(?![\u0900-\u097F])|बदल[ाी]\s*(?:गई|गयी|गया)"
                         r"|\bbadal\s+(?:di|diya|gayi|gai|gaya)\b", re.IGNORECASE)
_ENGLISH_CLAIM = re.compile(r"\b(cancell?ed|rescheduled|moved)\b", re.IGNORECASE)
# "can be cancelled up to 2 hours before", "has not been cancelled": no claim that it was done
_NOT_DONE = {"can", "could", "may", "cannot", "not", "never", "if", "be", "once", "until", "unless", "hasn", "isn", "wasn"}


def _claims(reply: str) -> set[str]:
    found = set()
    if _CANCEL_CLAIM.search(reply):
        found.add(CANCELLED)
    if _MOVE_CLAIM.search(reply):
        found.add(MOVED)
    for m in _ENGLISH_CLAIM.finditer(reply):
        before = re.findall(r"[a-z]+", re.split(r"[.!?\n]", reply[:m.start()])[-1].lower())[-4:]
        if not _NOT_DONE.intersection(before):
            found.add(CANCELLED if m.group(1).lower().startswith("cancel") else MOVED)
    return found


def checked_reply(reply: str, phone: str, lang: str) -> str:
    """The model's reply, or the real bookings when it says something was cancelled or moved and that is not true."""
    claims = _claims(reply)
    if not claims:
        return reply
    named = [storage.get("calendar", j) for j in set(re.findall(r"JOB-\w+", reply.upper()))]
    me = same_person.ids(phone)
    mine = [e for e in named if e and e.get("phone") in me]
    if named and len(mine) == len(named):
        # Talking about an earlier change that really happened
        if ((CANCELLED not in claims or all(e["status"] == "cancelled" for e in mine))
                and (MOVED not in claims or all(e.get("moved_at") for e in mine))):
            return reply
    return status_text(phone, lang)


def line(event: dict, lang: str) -> str:
    return f"{event['id']}: {event['service']}, {when(event['start'], lang)}"


def list_text(phone: str, lang: str) -> str:
    """Every upcoming booking, straight from the calendar."""
    events = upcoming(phone)
    if not events:
        return _TEXTS[lang]["no_bookings"]
    return _TEXTS[lang]["list"].format(jobs="\n".join(f"• {line(e, lang)}" for e in events))


def all_text(results: list[tuple[str, dict]], lang: str, worker_name: str) -> str:
    """After "cancel all": one line with the real result for each booking."""
    kinds = {CANCELLED: "all_cancelled", ALREADY_CANCELLED: "all_cancelled", TOO_LATE: "all_too_late"}
    return "\n\n".join([_TEXTS[lang]["all_header"]] + [
        _TEXTS[lang][kinds.get(result, "all_failed")].format(job=line(e, lang), worker=worker_name) for result, e in results])


def status_text(phone: str, lang: str) -> str:
    """Nothing was changed, and the bookings as they really are."""
    events = upcoming(phone)
    if not events:
        return _TEXTS[lang]["none"]
    jobs = "\n".join(f"• {line(e, lang)}" for e in events)
    return _TEXTS[lang]["status"].format(jobs=jobs)
