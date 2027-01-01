"""Whose assistant a Telegram message is for. Everybody writes to the same bot, so this is decided here, by code only.

people (one document for each account that opened a worker's link, or that is a worker):
    {id: chat ID, worker: whose customer they are now, seen: [every worker they wrote to], working: True while a worker
    uses their own account as the worker}
Without a document a person is Ravi's customer, as everybody was before there were other workers.

A link t.me/<bot>?start=w_<worker> makes the person who opens it that worker's customer. Buttons carry the worker they
were sent for ("kumar~yes:<id>"), so an old button still reaches the right one.
"""
import json
import re

from . import post_job, storage, worker_only, workers

LINK = "w_"
TALK = "talk"  # button data: write to the worker of this button from now on
_TAG = re.compile(r"([a-z0-9][a-z0-9-]{1,39})~(.*)", re.DOTALL)


def save(chat_id, **changes) -> None:
    chat_id = str(chat_id)
    storage.create("people", {"id": chat_id})
    storage.change_if("people", chat_id, {}, changes)


def own_worker(chat_id, ravi_chat: str) -> str:
    """The worker this account belongs to, '' for everybody else."""
    chat_id = str(chat_id)
    if ravi_chat and chat_id == ravi_chat:
        return workers.RAVI
    return next((w["id"] for w in storage.all_docs("workers") if w.get("active") is True and str(w.get("chat_id")) == chat_id), "")


def is_open(worker_id: str) -> bool:
    """Does Saatchi answer for this worker now?"""
    return worker_id == workers.RAVI or (storage.get("workers", worker_id) or {}).get("active") is True


def link_target(text: str) -> str | None:
    """'/start w_kumar' -> 'kumar'. None for every other message."""
    parts = text.split()
    if len(parts) == 2 and worker_only.command_name(text) == "/start" and parts[1].startswith(LINK):
        return parts[1][len(LINK):].lower()
    return None


def become_customer(chat_id, worker_id: str) -> None:
    person = storage.get("people", str(chat_id)) or {}
    seen = [w for w in person.get("seen") or [] if w != worker_id]
    save(chat_id, worker=worker_id, seen=[*seen, worker_id][-20:], working=False)


def become_worker(chat_id) -> None:
    save(chat_id, working=True)


def knows(chat_id) -> bool:
    """Did this person open a worker's link, or choose the sample?"""
    return bool((storage.get("people", str(chat_id)) or {}).get("worker"))


def is_customer(chat_id) -> bool:
    """Is this person writing as a customer now? Also true for a worker who opened a link, perhaps their own."""
    person = storage.get("people", str(chat_id)) or {}
    return bool(person.get("worker")) and not person.get("working", True)


def of_message(chat_id, ravi_chat: str, text: str = "") -> str:
    """The worker whose data this message may use."""
    person, own = storage.get("people", str(chat_id)) or {}, own_worker(chat_id, ravi_chat)
    customer_of = person.get("worker")
    if own and (not customer_of or person.get("working", True)):
        return own
    if own and worker_only.command_name(text) in worker_only.COMMANDS - {"/paid"}:
        return own  # /done, /summary: nobody writes these as a customer
    current = customer_of or workers.RAVI
    return _waits_for(str(chat_id), text, [current, *reversed(person.get("seen") or [])], own) or current


def _waits_for(chat_id: str, text: str, candidates: list[str], own: str) -> str:
    """CONFIRM, PAID and a rating go to the worker who asked for them, also when the customer wrote to another one since.
    '' when nobody waits for this answer."""
    plain = text.strip().lower()
    is_paid, job_id = worker_only.parse_paid(text)
    if not (plain in post_job.CONFIRM_WORDS or is_paid or re.match(r"[1-5](?!\d)", plain)):
        return ""
    for n, worker_id in enumerate(dict.fromkeys(candidates)):
        if worker_id == own or not is_open(worker_id):
            continue
        with workers.acting_for(worker_id):
            # A bare "2" may answer a question of the worker they write to now, so for another one it must be a clear rating
            if post_job.waits_for(chat_id, text, is_paid, job_id, sure=n > 0):
                return worker_id
    return ""


def mark(data: str) -> str:
    """Button data with the worker it is sent for. Ravi's has no mark."""
    now = workers.current_id()
    return data if now == workers.RAVI else f"{now}~{data}"


def split_tap(query: dict) -> str:
    """The worker a button belongs to. Takes the mark off the button's data."""
    m = _TAG.fullmatch(query.get("data") or "")
    if not m:
        return workers.RAVI  # his buttons have no mark, like those from before
    query["data"] = m[2]
    return m[1]


def _header(chat_id: str, ravi_chat: str) -> tuple[str, bool]:
    """(line above a message, is it from a worker they do not write to now). '' when there is no doubt who writes to whom."""
    now, person = workers.current_id(), storage.get("people", chat_id) or {}
    own = own_worker(chat_id, ravi_chat)
    writes_to = person.get("worker") or (own or workers.RAVI)
    as_worker = bool(own) and (not person.get("worker") or person.get("working", True))
    if own == now and (as_worker or writes_to == now):  # the second: they try their own assistant
        return "", False
    if own == now:
        return f"🛠 {workers.current()['business']}", False
    other = as_worker or writes_to != now
    if own or other:
        return f"👤 Customer ➜ {workers.current()['name']}", other
    return "", False


def prepare(method: str, params: dict, ravi_chat: str) -> dict:
    """Every Telegram call passes here. Marks the buttons with the worker, and says above the message which worker it is
    about when that is not clear: for a worker who is also a customer, and for a customer of several workers."""
    try:
        now = workers.current_id()
    except storage.NoWorker:
        return params  # sign-up and other messages from Saatchi itself
    params = dict(params)
    if method == "sendMessage" and params.get("chat_id"):
        try:
            header, other = _header(str(params["chat_id"]), ravi_chat)
        except Exception as e:  # database not reachable: the message matters more
            print("Reading the role failed:", type(e).__name__)
            header, other = "", False
        if header:
            params["text"] = f"{header}\n\n{params['text']}"[:4096]
        if other and not params.get("reply_markup"):
            params["reply_markup"] = json.dumps({"inline_keyboard": [[
                {"text": f"💬 {workers.current()['name']}", "callback_data": TALK}]]})
    if params.get("reply_markup") and now != workers.RAVI:
        markup = json.loads(params["reply_markup"])
        for row in markup.get("inline_keyboard", []):
            for button in row:
                if "callback_data" in button:
                    button["callback_data"] = mark(button["callback_data"])
        params["reply_markup"] = json.dumps(markup)
    return params

