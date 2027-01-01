"""Reminds a customer who confirmed the work but has not paid: on the next day, and once more two days later.

After that only the worker sees it, in the morning summary (worker_day.py). Nothing goes to somebody who said they paid.
"""
from datetime import datetime, time as clock

from . import channels, language, storage, workers
from .post_job import _TZ, unpaid_records

DAY_START, DAY_END = clock(10, 0), clock(19, 0)
FIRST, SECOND = "pay_reminder_1", "pay_reminder_2"
AFTER = ((SECOND, 3), (FIRST, 1))  # days after CONFIRM
LAST_DAY = 7  # older invoices are left alone

_TEXTS = {
    language.ENGLISH: ("💰 A reminder about your payment to {worker}.\n\nWork: {service}\nAmount: ₹{amount}\n{pay_to}\nJob ID: {job_id}\n\nIf you have paid already, please reply PAID.",
                       "Please pay {worker} directly."),
    language.TANGLISH: ("💰 {worker}-ku kudukka vendiya payment pathi oru reminder.\n\nVelai: {service}\nAmount: ₹{amount}\n{pay_to}\nJob ID: {job_id}\n\nMunnadiye kuduthirundha PAID nu reply pannunga.",
                        "Payment-a {worker}-kitta neradiya kudunga."),
    language.TAMIL: ("💰 {worker} அவர்களுக்குக் கொடுக்க வேண்டிய பணம் பற்றிய நினைவூட்டல்.\n\nவேலை: {service}\nதொகை: ₹{amount}\n{pay_to}\nJob ID: {job_id}\n\nஏற்கனவே கொடுத்திருந்தால் PAID என்று பதில் அனுப்புங்கள்.",
                     "பணத்தை {worker} அவர்களிடம் நேரடியாகக் கொடுங்கள்."),
    language.HINDI: ("💰 {worker} के पेमेंट की याद दिलाने के लिए।\n\nकाम: {service}\nरकम: ₹{amount}\n{pay_to}\nJob ID: {job_id}\n\nअगर पैसे दे दिए हैं तो PAID लिखकर भेजिए।",
                     "पेमेंट सीधे {worker} को दीजिए।"),
}


def due(record: dict, now: datetime) -> str | None:
    """Which reminder this invoice should get right now, if any."""
    if record.get("test") or record.get("customer_says_paid") or not DAY_START <= now.time() < DAY_END:
        return None
    days = (now.date() - datetime.strptime(record["verified_at"], "%Y-%m-%d %H:%M").date()).days
    if days > LAST_DAY:
        return None
    kind = next((flag for flag, after in AFTER if days >= after), None)
    return kind if kind and not record.get(kind) else None


def text(record: dict, lang: str) -> str:
    words, direct = _TEXTS[lang]
    worker, upi = workers.current()["name"], workers.upi_id()
    return words.format(worker=worker, pay_to=f"UPI ID: {upi}" if upi else direct.format(worker=worker),
                        service=record["service"], amount=record["amount"], job_id=record["job_id"])


def send_due(send, now: datetime | None = None) -> int:
    """send(chat_id, text) delivers on Telegram. Returns how many were sent."""
    now, sent = now or datetime.now(_TZ), 0
    for record in unpaid_records():
        kind = due(record, now)
        if not kind or not storage.claim("work_records", record["job_id"], kind):
            continue
        try:
            customer = channels.from_address(record["customer_chat_id"])
            channels.deliver(send, customer, text(record, language.of_customer(storage.get("customers", customer))))
            sent += 1
        except Exception as e:
            print("Payment reminder failed:", record["job_id"], type(e).__name__)
            if not channels.cannot_deliver(e):
                storage.release("work_records", record["job_id"], kind)
    return sent
