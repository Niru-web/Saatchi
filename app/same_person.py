"""The same customer on Telegram, WhatsApp and the website, recognised by the phone number.

Only a number that is proven counts: WhatsApp shows it, Telegram says that it belongs to the account (contact["verified"]), and on the
website the customer types a code from one of those chats, see web_code.py. A number that was only typed never leads to anybody's data.

Nothing is moved or merged in the database: each channel keeps its own record, and the others are looked up by the number. Always inside
one worker's data, so another worker never learns that somebody is a customer here.
"""
from . import channels, storage


def number(record: dict | None) -> str:
    """The proven number, '' without one."""
    record = record or {}
    customer_id = record.get("_id") or ""
    if channels.of(customer_id) == channels.WHATSAPP:
        shown = customer_id.partition(":")[2]
        return shown if shown.startswith("+") else ""
    contact = record.get("contact") or {}
    return contact.get("phone") or "" if contact.get("verified") is True else ""


def others(record: dict | None) -> list[dict]:
    """The records of the same person on other channels, the newest first."""
    phone = number(record)
    if not phone:
        return []
    found = [r for r in storage.find_customers_by_phone(phone) if r["_id"] != record["_id"]]
    return sorted(found, key=lambda r: r.get("last_contact") or "", reverse=True)


def ids_of(record: dict) -> set[str]:
    return {record["_id"], *(r["_id"] for r in others(record))}


def ids(customer_id: str) -> set[str]:
    """Every ID of this person, always with the given one."""
    return {customer_id, *(r["_id"] for r in others(storage.get("customers", customer_id) or {"_id": customer_id}))}


def fill(record: dict) -> None:
    """What the customer already said on another channel, so nobody asks again. What this record has stays."""
    for other in others(record):
        # The name from the website's form is promised to the worker only, and the AI model reads this record
        if not record.get("name") and channels.of(other["_id"]) != channels.WEB:
            record["name"] = other.get("name")
        record["address"] = record.get("address") or other.get("address")
        record["preferences"] += [p for p in other.get("preferences") or [] if p not in record["preferences"]]
        known = {n["text"] for n in record["notes"]}
        record["notes"] = [n for n in other.get("notes") or [] if n["text"] not in known] + record["notes"]
