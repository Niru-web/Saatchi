"""One-tap worker approval: sends escalated requests to the worker with YES / NO buttons on Telegram,
and tells the customer what the worker answered.

call(method, **params) is the Telegram API function from telegram_bot.py.
"""
import json
import urllib.error
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config, storage
from .memory import CustomerMemory

_TZ = ZoneInfo(config.TIMEZONE)

YES, NO = "yes", "no"
STATUS = {YES: "approved", NO: "declined"}
TITLES = {"job": "🙋 UNGA OK VENUM", "emergency": "🚨 EMERGENCY", "other": "📩 CUSTOMER MESSAGE"}


def _cannot_deliver(error: Exception) -> bool:
    """400/403: the person blocked the bot or never started it, so trying again cannot help."""
    return isinstance(error, urllib.error.HTTPError) and error.code in (400, 403)


def worker_text(ticket: dict) -> str:
    lines = [TITLES[ticket["kind"]], "", f"Customer: {ticket.get('customer_name') or 'Pudhu customer'}"]
    if ticket.get("customer_address"):
        lines.append(f"Address: {ticket['customer_address']}")
    lines += [f"Velai: {ticket['summary']}", f"Reason: {ticket['reason']}"]
    quote = ticket.get("quote")
    if quote:
        lines.append("")
        lines += [f"• {q['item']} x{q['qty']}: ₹{q['amount']}" for q in quote["lines"]]
        lines.append(f"Labour quote: ₹{quote['labour_total']}")
    if ticket["kind"] != "other":
        lines += ["", "Indha velai eduthukalaama?"]
    return "\n".join(lines)[:3500]  # Telegram allows 4096 characters


def customer_text(ticket: dict, answer: str, worker_name: str) -> str:
    if ticket["kind"] == "emergency":
        if answer == YES:
            return (f"✅ {worker_name} unga emergency request-a paathu OK sollitaaru.\n\n"
                    "Main switch off-laye vainga, board pakkam pogaadheenga. "
                    "Unga address and phone number inga anuppunga.")
        return (f"❌ Sorry, {worker_name}-aala ippo vara mudiyala.\n\n"
                "Main switch off-laye vainga, vera electrician-a udane koopidunga.")
    if answer == YES:
        quote = ticket.get("quote")
        price = f"Labour quote: ₹{quote['labour_total']} (parts extra, final price on site)\n" if quote else ""
        return (f"✅ {worker_name} unga velaikku OK sollitaaru!\n\nVelai: {ticket['summary']}\n{price}\n"
                "Endha naal, enna neram varanum nu sollunga, book pannidaren.")
    return (f"❌ Sorry, {worker_name}-aala indha velai ippo eduthuka mudiyala.\n\nVelai: {ticket['summary']}\n\n"
            "Vera edhaavadhu help venumna sollunga.")


def send_pending(call, worker_chat_id: str) -> int:
    """Send the worker every request that has not been sent yet. Returns how many were sent."""
    if not worker_chat_id:
        return 0
    sent = 0
    for ticket in storage.all_docs("worker_inbox"):
        # Tickets without a kind were saved before this feature existed: too old to ask about now
        if not ticket.get("kind") or ticket.get("sent") or not storage.claim("worker_inbox", ticket["id"], "sent"):
            continue
        params = {}
        if ticket["kind"] != "other":
            params["reply_markup"] = json.dumps({"inline_keyboard": [[
                {"text": "✅ YES", "callback_data": f"{YES}:{ticket['id']}"},
                {"text": "❌ NO", "callback_data": f"{NO}:{ticket['id']}"},
            ]]})
        try:
            call("sendMessage", chat_id=worker_chat_id, text=worker_text(ticket), **params)
            sent += 1
        except Exception as e:
            print("Worker request failed:", ticket["id"], type(e).__name__)
            if not _cannot_deliver(e):
                storage.release("worker_inbox", ticket["id"], "sent")
    return sent


def _save_on_customer(ticket: dict, message: str = "") -> None:
    """Put the worker's answer in the customer's memory, so the agent knows it in the next turn."""
    record = storage.get("customers", ticket["customer_phone"])
    if not record:
        return
    for t in record["open_tickets"]:
        if t.get("id") == ticket["id"]:
            t.update(status=ticket["status"], answered_at=ticket["answered_at"])
    if message:
        CustomerMemory.add_turn(record, "assistant", message)
    storage.update("customers", record)


def _decide(call, ticket_id: str, answer: str, worker_name: str) -> tuple[str, str]:
    """Returns (short note for the worker, new text for the request message or '' to leave it as it is)."""
    ticket = storage.get("worker_inbox", ticket_id)
    if not ticket or answer not in STATUS:
        return "Indha request kedaikala.", ""
    if not storage.claim("worker_inbox", ticket_id, "answered"):
        return "Idhukku already answer pannitteenga.", ""
    try:
        # "answered" is repeated here because this ticket was read before the claim
        ticket.update(answered=True, status=STATUS[answer],
                      answered_at=datetime.now(_TZ).isoformat(timespec="seconds"))
        storage.update("worker_inbox", ticket)
        _save_on_customer(ticket)
        message = customer_text(ticket, answer, worker_name)
        delivered = True
        try:
            call("sendMessage", chat_id=ticket["customer_phone"].lstrip("+"), text=message)
        except Exception as e:
            if not _cannot_deliver(e):
                raise
            delivered = False
    except Exception as e:
        # Network or database problem: keep the buttons, so the worker can tap again
        print("Worker answer failed:", ticket_id, type(e).__name__)
        storage.release("worker_inbox", ticket_id, "answered")
        return "Customer-ku message pogala. Konjam neram kazhichu thirumba tap pannunga.", ""

    if delivered:
        try:
            _save_on_customer(ticket, message)
        except Exception as e:  # the customer already has the message, so never send it twice
            print("Saving the answer in the chat failed:", type(e).__name__)
    label = "✅ YES" if answer == YES else "❌ NO"
    note = "Customer-ku sollitten." if delivered else "Aana customer-ku message poga mudiyala."
    return f"{label}. {note}", f"{worker_text(ticket)}\n\n{label} nu sonneenga. {note}"


def handle_tap(call, query: dict, worker_chat_id: str, worker_name: str) -> None:
    """Handle one tap on a YES / NO button."""
    message = query.get("message") or {}
    chat_id = str((message.get("chat") or {}).get("id") or "")
    new_text = ""
    if not worker_chat_id or chat_id != worker_chat_id:
        note = "Worker mattum dhaan answer panna mudiyum."
    else:
        answer, _, ticket_id = (query.get("data") or "").partition(":")
        note, new_text = _decide(call, ticket_id, answer, worker_name)
    # Both calls only update the worker's screen. Telegram refuses the first one for an old tap.
    for method, params in (
        ("answerCallbackQuery", {"callback_query_id": query["id"], "text": note}),
        ("editMessageText", {"chat_id": chat_id, "message_id": message.get("message_id"), "text": new_text}),
    ):
        if method == "editMessageText" and not new_text:
            continue
        try:
            call(method, **params)
        except Exception as e:
            print(method, "failed:", type(e).__name__)
