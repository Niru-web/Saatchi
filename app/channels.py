"""Where a customer writes from, and how a message reaches them.

The customer's ID (_id in "customers", "phone" in "calendar") says which channel it is:
    +123456789              Telegram, the chat ID
    web:<hash>              the website
    whatsapp:+919876543210  WhatsApp, or whatsapp:IN.<id> when WhatsApp does not show the number
The address is the same without the "+": what Telegram calls chat_id, and what work records keep as customer_chat_id.
"""
import re
import urllib.error

from .phone import normalize_phone

TELEGRAM, WEB, WHATSAPP = "telegram", "web", "whatsapp"

# channel -> function(customer_id, text). Telegram is not here: its function is given to deliver()
senders = {}


class NoSender(Exception):
    """This channel cannot be written to."""


def of(customer_id: str) -> str:
    kind, colon, _ = customer_id.partition(":")
    return kind if colon else TELEGRAM


def customer_id(raw: str) -> str:
    """The ID for what a channel gives us: '+123', 'whatsapp:+91 98765 43210', 'web:<hash>' or a phone number."""
    raw = raw.strip()
    if raw.startswith(f"{WEB}:"):
        return raw
    if re.fullmatch(rf"{WHATSAPP}:[A-Z]{{2}}\.[A-Za-z0-9.]+", raw):
        return raw
    if raw.lower().startswith(f"{WHATSAPP}:"):
        return f"{WHATSAPP}:{normalize_phone(raw)}"
    return normalize_phone(raw)


def address(customer_id: str) -> str:
    return customer_id.lstrip("+")


def from_address(address) -> str:
    address = str(address)
    return address if ":" in address else f"+{address}"


def deliver(telegram_send, customer_id: str, text: str) -> None:
    """Send one message on the customer's own channel. telegram_send(chat_id, text) is used for Telegram only,
    so the ID of another channel can never reach a stranger there."""
    channel = of(customer_id)
    if channel == TELEGRAM:
        telegram_send(address(customer_id), text)
    elif channel in senders:
        senders[channel](customer_id, text)
    else:
        raise NoSender(channel)


def cannot_deliver(error: Exception) -> bool:
    """Trying again cannot help. 400/403: the person blocked the bot or never started it."""
    return isinstance(error, NoSender) or isinstance(error, urllib.error.HTTPError) and error.code in (400, 403)
