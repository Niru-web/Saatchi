"""The admin's list of customers, and deleting one of them for good: test data, and people who ask for it with /deletemydata.

/customers lists everybody with a command like /forget_1a2b3c. That one shows what would be deleted, with a button. Only the
tap on it deletes, and only after a fresh backup has arrived in the admin's chat. /forget_sample is the same for the whole sample worker.
"""
import hashlib
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from . import alerts, backup, channels, config, consent, language, same_person, storage, worker_only, workers
from .memory import customer_lock

_TZ = ZoneInfo(config.TIMEZONE)
SAMPLE = "sample"
REQUEST = "/deletemydata"
_TAP = "forget"  # button data: "forget:<code>", "forget:no"
_COMMAND = re.compile(r"/forget_([0-9a-z]+)")
# collection -> the field that says whose document it is. Work records keep channels.address()
_OWNED = {"customers": "_id", "calendar": "phone", "worker_inbox": "customer_phone", "worker_replies": "customer_phone", "web_chats": "id", "work_records": "customer_chat_id"}


def code(worker_id: str, customer_id: str) -> str:
    return hashlib.sha256(f"{worker_id}/{customer_id}".encode()).hexdigest()[:10]


def _documents(customer_id: str) -> dict[str, list[dict]]:
    """Everything the current worker has about a customer on one channel."""
    found = {}
    for name, field in _OWNED.items():
        me = channels.address(customer_id) if name == "work_records" else customer_id
        found[name] = [d for d in storage.all_docs(name) if str(d.get(field)) == me]
    jobs = {d["id"] for d in found["calendar"]} | {d["job_id"] for d in found["work_records"]}
    found["work_drafts"] = [d for d in storage.all_docs("work_drafts") if d.get("job_id") in jobs]
    return found


def _customers() -> dict[str, dict]:
    """{customer ID: {name, bookings, last}} of the current worker, also of people who have only a part of the documents."""
    found = {}

    def row(customer_id):
        return found.setdefault(customer_id, {"name": "", "bookings": 0, "last": ""})
    for c in storage.all_docs("customers"):
        row(c["_id"]).update(name=c.get("name") or "", last=c.get("last_contact") or c.get("first_seen") or "")
    for chat in storage.all_docs("web_chats"):
        r = row(chat["id"])
        r["last"] = r["last"] or chat.get("created_at") or ""
    for event in storage.all_docs("calendar"):
        row(event["phone"])["bookings"] += 1
    for record in storage.all_docs("work_records"):
        r = row(channels.from_address(record["customer_chat_id"]))
        if r["name"] in ("", "Customer"):
            r["name"] = record.get("customer_name") or ""
    return found


def _list() -> list[str]:
    lines = []
    for worker_id in [workers.RAVI, *(w["id"] for w in storage.all_docs("workers"))]:
        with workers.acting_for(worker_id):
            people, sample = _customers(), worker_id == workers.RAVI
            lines.append(f"🛠 {workers.current()['business']}{' (sample)' if sample else ''}: {len(people)} customers")
            if sample and people:
                lines.append(f"Ellame test data-na, motha sample-aiyum azhikka: /forget_{SAMPLE}")
            for customer_id, c in sorted(people.items(), key=lambda p: p[1]["last"], reverse=True):
                day = f"{datetime.fromisoformat(c['last']):%d %b}" if c["last"] else "?"
                lines.append(f"• {(c['name'] or 'Peyar illa')[:30]}, {channels.of(customer_id)}, {c['bookings']} booking, {day}: /forget_{code(worker_id, customer_id)}")
            lines.append("")
    return lines


def _find(wanted: str) -> tuple[str, str] | None:
    """(worker ID, customer ID)"""
    for worker_id in [workers.RAVI, *(w["id"] for w in storage.all_docs("workers"))]:
        with workers.acting_for(worker_id):
            for customer_id in _customers():
                if code(worker_id, customer_id) == wanted:
                    return worker_id, customer_id
    return None


def _upcoming(events: list[dict]) -> list[str]:
    now = datetime.now(_TZ)
    return [e["id"] for e in events if e["status"] == "booked" and datetime.fromisoformat(e["start"]) > now]


def _question(wanted: str) -> tuple[str, str]:
    """(text, buttons or '')"""
    if wanted == SAMPLE:
        with workers.acting_for(workers.RAVI):
            counts = {name: len(storage.all_docs(name)) for name in storage.COLLECTIONS if name not in storage.GLOBAL}
            title, jobs = f"Sample worker {workers.current()['business']}-oda ELLA data-vum", []
    else:
        found = _find(wanted)
        if not found:
            return "Indha customer ippo list-la illa. /customers anuppi paarunga.", ""
        with workers.acting_for(found[0]):
            same = sorted(same_person.ids(found[1]))
            parts = [_documents(i) for i in same]
            counts = {name: sum(len(p[name]) for p in parts) for name in parts[0]}
            title = f"{_customers()[found[1]]['name'] or 'Peyar illa'} ({workers.current()['business']})"
            if len(same) > 1:
                title += f"\nOre aalu, ore number: {', '.join(channels.of(i) for i in same)}. Ellaame serndhu azhiyum."
            jobs = _upcoming([e for p in parts for e in p["calendar"]]) if found[0] != workers.RAVI else []
    if jobs:
        return f"{title}: varapora booking irukku ({', '.join(jobs)}). Mudhalla adha cancel pannanum, apram azhikkalaam.", ""
    text = (f"🗑 Idha azhikkalaamaa?\n\n{title}\n\nCustomers: {counts['customers']}, bookings: {counts['calendar']}, invoices: {counts['work_records']}, "
            f"website chats: {counts['web_chats']}\n\nTap pannina, mudhalla backup inga varum, apram dhaan azhiyum.")
    if wanted != SAMPLE:
        text += " Nijamaana worker-oda mudinja velai kanakku (thogai, rating) irukkum, peyar and address mattum pogum."
    return text, json.dumps({"inline_keyboard": [[{"text": "🗑 Aama, azhi", "callback_data": f"{_TAP}:{wanted}"}, {"text": "Vendaam", "callback_data": f"{_TAP}:no"}]]})


def handle_message(call, chat_id, user_id, text: str, admin: str) -> bool:
    """/customers, /backup and /forget_... are for the admin only. False for every other message, and for everybody else."""
    command = worker_only.command_name(text)
    wanted = _COMMAND.fullmatch(command)
    if not admin or str(chat_id) != admin or str(user_id) != admin or not (wanted or command in ("/customers", "/backup")):
        return False
    if command == "/backup":
        call("sendMessage", chat_id=chat_id, text=_backup_note())
    elif command == "/customers":
        part = ""
        for line in _list():
            if len(part) + len(line) > 3900:
                call("sendMessage", chat_id=chat_id, text=part)
                part = ""
            part += line + "\n"
        call("sendMessage", chat_id=chat_id, text=part)
    else:
        question, buttons = _question(wanted[1])
        call("sendMessage", chat_id=chat_id, text=question, **({"reply_markup": buttons} if buttons else {}))
    return True


send_backup = None  # function() -> bool, set by telegram_bot.py. Raises when the file did not arrive


def _backup_note() -> str:
    try:
        return "✅ Backup mela irukku." if send_backup() else "MongoDB illa, so backup illa."
    except Exception as e:
        print("Backup failed:", type(e).__name__)
        return f"❌ Backup anuppa mudiyala ({type(e).__name__})."


def is_tap(query: dict) -> bool:
    return (query.get("data") or "").partition(":")[0] == _TAP


def handle_tap(call, query: dict, admin: str) -> None:
    message = query.get("message") or {}
    chat_id = str((message.get("chat") or {}).get("id") or "")
    wanted = query["data"].partition(":")[2]
    if not admin or chat_id != admin or str((query.get("from") or {}).get("id")) != admin:
        call("answerCallbackQuery", callback_query_id=query["id"], text="Admin mattum dhaan.")
        return
    try:
        call("answerCallbackQuery", callback_query_id=query["id"])
    except Exception as e:  # Telegram refuses this for an old tap
        print("answerCallbackQuery failed:", type(e).__name__)
    if wanted == "no":
        result = "Edhuvum azhikkala."
    else:
        try:
            result = _delete(wanted)
        except Exception as e:
            print("Deleting failed:", type(e).__name__)
            result = f"❌ Mudikka mudiyala ({type(e).__name__}). /customers anuppi enna irukku nu paarunga."
    call("editMessageText", chat_id=chat_id, message_id=message.get("message_id"), text=result)


def _delete(wanted: str) -> str:
    text, buttons = _question(wanted)  # again: a booking may have come since
    if not buttons:
        return text
    send_backup()  # when it does not arrive, nothing is deleted
    if wanted == SAMPLE:
        with workers.acting_for(workers.RAVI):
            for name, (_, field) in storage.COLLECTIONS.items():
                if name not in storage.GLOBAL:
                    for doc in storage.all_docs(name):
                        storage.delete(name, doc[field])
        return "✅ Sample worker-oda ella data-vum azhinjiduchu. Backup mela irukku."
    worker_id, customer_id = _find(wanted)
    with workers.acting_for(worker_id):
        for same in same_person.ids(customer_id):  # somebody who wants to be forgotten means every chat
            _delete_one(worker_id, same)
    return "✅ Azhinjiduchu. Backup mela irukku."


def _delete_one(worker_id: str, customer_id: str) -> None:
    with customer_lock(customer_id):
        for name, docs in _documents(customer_id).items():
            for doc in docs:
                key = doc[storage.COLLECTIONS[name][1]]
                if name == "work_records" and worker_id != workers.RAVI and not doc.get("test"):
                    # The worker's own accounts and rating stay, without the person
                    storage.change_if(name, key, {}, {"customer_chat_id": "deleted", "customer_name": "Customer", "address": "", "notes": "", "review": None})
                else:
                    storage.delete(name, key)
    _forget_person(worker_id, customer_id)


def _forget_person(worker_id: str, customer_id: str) -> None:
    """Whose customer somebody is, see routing.py. Kept when they also write to another worker or are one themselves."""
    me = customer_id if ":" in customer_id else channels.address(customer_id)
    person = storage.get("people", me)
    if not person or person.get("working") or set(person.get("seen") or [worker_id]) != {worker_id} or storage.get("signups", me):
        return
    for doc in storage.all_docs("people"):
        if doc["id"] == me or doc.get("customer") == me:
            storage.delete("people", doc["id"])


def asked_by_customer(customer_id: str, text: str, lang: str = "") -> str:
    """The answer to /deletemydata, '' for every other message. The admin deletes, so that an upcoming job is not lost by accident."""
    if worker_only.command_name(text) != REQUEST:
        return ""
    record = storage.get("customers", customer_id)
    t, worker = consent.TEXTS[lang or language.of_customer(record)], workers.current()
    sent = alerts.tell(f"🗑 DATA DELETE PANNA KETTURUKKAANGA\n\nCustomer: {(record or {}).get('name') or 'Peyar illa'}\nWorker: {worker['business']}\n\n"
                       f"Paathu azhikka: /forget_{code(workers.current_id(), customer_id)}")
    return t["delete" if sent else "delete_failed"].format(worker=worker["name"])
