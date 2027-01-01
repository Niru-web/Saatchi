"""The chat a website customer sees, kept in "web_chats" because nobody can send them a message later.

Everything for them is added here: replies, the worker's YES or NO, reminders. The page asks for new messages.
{id, version, messages: [{n, role, text, at, buttons, cid, invoice, kind}], form, pending, created_at}
form: "contact" while the page shows the name and number form. pending: messages that wait for a number before the worker gets them.
"""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from . import channels, config, storage

_TZ = ZoneInfo(config.TIMEZONE)
KEEP = 300


def _now() -> str:
    return datetime.now(_TZ).isoformat(timespec="seconds")


def create(customer_id: str) -> None:
    storage.create("web_chats", {"id": customer_id, "version": 0, "messages": [], "form": "", "pending": [], "created_at": _now()})


def get(customer_id: str) -> dict | None:
    return storage.get("web_chats", customer_id)


def _change(customer_id: str, edit) -> bool:
    """edit(chat) changes it in place, or returns False to change nothing. Repeated when another server was faster."""
    for _ in range(20):
        chat = get(customer_id)
        if not chat:
            raise LookupError("no such website chat")
        version = chat["version"]
        if edit(chat) is False:
            return False
        chat["messages"] = chat["messages"][-KEEP:]
        changes = {k: v for k, v in chat.items() if k != "id"}
        if storage.change_if("web_chats", customer_id, {"version": version}, {**changes, "version": version + 1}):
            return True
    raise RuntimeError("the chat keeps changing")


def _append(chat: dict, role: str, text: str, buttons: str = "", cid: str = "", invoice: str = "", kind: str = "") -> None:
    rows = json.loads(buttons)["inline_keyboard"] if buttons else []
    n = chat["messages"][-1]["n"] + 1 if chat["messages"] else 1
    chat["messages"].append({"n": n, "role": role, "text": text, "at": _now(), "cid": cid, "invoice": invoice, "kind": kind, "buttons": [
        {"text": b["text"], "data": b["callback_data"]} for row in rows for b in row]})


def said(customer_id: str, text: str, cid: str, tapped: str = "") -> bool:
    """Save what the customer sent. False when this exact sending is already here: on a bad connection the page sends again."""
    def edit(chat):
        if any(m["cid"] == cid for m in chat["messages"]):
            return False
        for m in chat["messages"]:  # every button works once
            if tapped and any(b["data"] == tapped for b in m["buttons"]):
                m["buttons"] = []
        _append(chat, "customer", text, cid=cid)
    return _change(customer_id, edit)


def reply(customer_id: str, text: str, buttons: str = "", form: str | None = None, invoice: str = "", kind: str = "") -> None:
    """invoice: a job ID. Its PDF is shown above the text, as on Telegram. kind: "slip" for a confirmed booking."""
    def edit(chat):
        if invoice:
            _append(chat, "assistant", f"INV-{invoice}.pdf", invoice=invoice)
        _append(chat, "assistant", text, buttons, kind=kind)
        if form is not None:
            chat["form"] = form
    _change(customer_id, edit)


def hold(customer_id: str, text: str) -> None:
    """Keep a message for the worker until there is a number he can call."""
    _change(customer_id, lambda chat: chat.update(pending=[*chat["pending"], text][-3:]))


def take_held(customer_id: str) -> list[str]:
    held = []

    def edit(chat):
        held[:] = chat["pending"]
        chat["pending"] = []
    _change(customer_id, edit)
    return held


# Reminders and the worker's answers arrive here, see channels.deliver()
channels.senders[channels.WEB] = reply
