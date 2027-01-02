"""Weeks 7-10: Verified Work Record, PDF Invoice + UPI Link, Ratings & Profile Stats."""
from datetime import datetime
import textwrap
from pathlib import Path
from urllib.parse import quote

import qrcode
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app import channels, config, language, ratings, storage, workers

INVOICES_DIR = config.DATA_DIR / "invoices"

# Customers must reply CONFIRM and PAID in English letters, so these words are the same in every language
_TEXTS = {
    language.TANGLISH: {
        "done": "🛠️ Work Completed Update ({job_id})\n\nService: {service}\nNotes: {notes}\nTotal Amount: {amount}\n\n"
                "Velai sariya mudinjidhu na **CONFIRM** nu reply pannunga. Verified PDF invoice{qr} udane varum!",
        "qr": " + UPI payment QR",
        "verified": "Work Record Verified ({job_id})!\n\nUnga Verified PDF Invoice mela anuppirukken.\n"
                    "Amount: {amount}\n{pay_to}\n\nPayment mudinjadhum PAID nu reply pannunga!",
        "pay_worker": "Payment-a worker-kitta neradiya kudunga.",
        "rated": "{stars}/5 rating saved to {worker} verified profile! Romba nandri.",
    },
    language.ENGLISH: {
        "done": "🛠️ Work completed ({job_id})\n\nService: {service}\nNotes: {notes}\nTotal amount: {amount}\n\n"
                "If the work is done properly, please reply CONFIRM. Your verified PDF invoice{qr} will come right away!",
        "qr": " with a UPI payment QR",
        "verified": "Work record verified ({job_id})!\n\nYour verified PDF invoice is above.\n"
                    "Amount: {amount}\n{pay_to}\n\nPlease reply PAID after the payment!",
        "pay_worker": "Please pay the worker directly.",
        "rated": "Your {stars}/5 rating is saved on {worker}'s verified profile. Thank you very much!",
    },
    language.TAMIL: {
        "done": "🛠️ வேலை முடிந்தது ({job_id})\n\nவேலை: {service}\nகுறிப்பு: {notes}\nமொத்த தொகை: {amount}\n\n"
                "வேலை சரியாக முடிந்திருந்தால் CONFIRM என்று பதில் அனுப்புங்கள். சரிபார்க்கப்பட்ட PDF இன்வாய்ஸ்{qr} உடனே வரும்!",
        "qr": " (UPI QR உடன்)",
        "verified": "வேலை உறுதி செய்யப்பட்டது ({job_id})!\n\nஉங்கள் PDF இன்வாய்ஸ் மேலே உள்ளது.\n"
                    "தொகை: {amount}\n{pay_to}\n\nபணம் செலுத்திய பிறகு PAID என்று பதில் அனுப்புங்கள்!",
        "pay_worker": "பணத்தை வேலை செய்தவரிடம் நேரடியாகக் கொடுங்கள்.",
        "rated": "உங்கள் {stars}/5 ரேட்டிங் {worker} அவர்களின் பக்கத்தில் சேமிக்கப்பட்டது. மிக்க நன்றி!",
    },
    language.HINDI: {
        "done": "🛠️ काम पूरा हो गया ({job_id})\n\nकाम: {service}\nनोट: {notes}\nकुल रकम: {amount}\n\n"
                "अगर काम ठीक से हुआ है तो CONFIRM लिखकर भेजिए। आपका PDF इनवॉइस{qr} तुरंत आएगा!",
        "qr": " (UPI QR के साथ)",
        "verified": "काम की पुष्टि हो गई ({job_id})!\n\nआपका PDF इनवॉइस ऊपर है।\n"
                    "रकम: {amount}\n{pay_to}\n\nपेमेंट के बाद PAID लिखकर भेजिए!",
        "pay_worker": "पेमेंट सीधे काम करने वाले को दीजिए।",
        "rated": "आपकी {stars}/5 रेटिंग {worker} की प्रोफ़ाइल पर सेव हो गई है। बहुत धन्यवाद!",
    },
}


def _customer_texts(chat_id: str) -> dict:
    return _TEXTS[language.of_customer(storage.get("customers", channels.from_address(chat_id)))]


def done_text(record: dict) -> str:
    """Asks the customer to confirm the finished work."""
    texts = _customer_texts(record["customer_chat_id"])
    return texts["done"].format(**{k: record[k] for k in ("job_id", "service", "notes")}, amount=workers.money_short(record["amount"]),
                                qr=texts["qr"] if workers.upi_id() else "")


def _pdf_text(value: str, instead: str) -> str:
    """The PDF is always in English: its font draws Tamil and Hindi letters as black boxes, and ReportLab puts their
    vowel signs in the wrong place even with another font. A value in such letters is replaced as a whole."""
    value = str(value or "").replace("₹", "Rs. ")
    if any(c.isalpha() and not c.encode("cp1252", "ignore") for c in value):
        return instead
    return value.encode("cp1252", "ignore").decode("cp1252").strip() or instead  # without emoji


def _now() -> str:
    return datetime.now(workers.tz()).strftime("%Y-%m-%d %H:%M")


def load_records() -> list[dict]:
    return storage.all_docs("work_records")


def _some_work() -> str:
    """For a job without a name."""
    trades = workers.trades(workers.current())
    if len(trades) > 1:
        return "Service"
    trade = trades[0]
    return "Electrical Service" if trade == "Electrician" else f"{trade} work"


def find_job_owner(job_id: str) -> tuple[str | None, dict | None]:
    job_id = job_id.strip().upper()
    # A customer of two channels has the job in both memories. The one who booked it is asked to confirm and to pay
    event = storage.get("calendar", job_id)
    customer = storage.get("customers", event["phone"]) if event else None
    job = next((j for j in (customer or {}).get("jobs", []) if j["job_id"] == job_id), None)
    if not job:
        customer = storage.find_customer_by_job(job_id)
        if not customer:
            return None, None
        job = next(j for j in customer["jobs"] if j["job_id"] == job_id)
    return channels.address(customer["_id"]), {**job, "customer_name": customer.get("name") or "Customer"}


def create_work_record(job_id: str, amount: int, notes: str = "", worker_chat: str = "") -> tuple[dict | None, str]:
    """(record, "ok"), or (None, why not). Only for a real booking, and never again once the customer has confirmed it: otherwise a
    worker could make verified jobs and ratings up, or wipe out a bad one. worker_chat: a booking from it is the worker's own."""
    job_id = job_id.strip().upper()
    cust_id, job = find_job_owner(job_id)
    event = storage.get("calendar", job_id)
    if not job:
        return None, workers.say(f"Job ID {job_id} kedaikala. Correct ID podunga (e.g. /done JOB-4E094E 200).",
                                 f"I cannot find {job_id}. Please check the job ID (e.g. /done JOB-4E094E 200).")
    if event and event.get("status") == "cancelled":
        return None, workers.say(f"{job_id} cancel aana booking, so edhuvum save pannala.", f"{job_id} was cancelled, so nothing was saved.")
    old = storage.get("work_records", job_id)
    if old and old.get("status") != "awaiting_confirmation":
        paid = workers.money_short(old["amount"])
        return None, workers.say(f"{job_id} customer munnadiye confirm pannitaanga ({paid}), so edhuvum maathala.",
                                 f"The customer has already confirmed {job_id} ({paid}), so nothing was changed.")

    record = {
        "job_id": job_id,
        "customer_chat_id": cust_id,
        "customer_name": job.get("customer_name", "Customer"),
        "service": job.get("service") or _some_work(),
        "address": job.get("address", ""),
        "amount": int(amount),
        "notes": notes or "Completed as requested",
        "status": "awaiting_confirmation",
        "completed_at": _now(),
        "verified_at": None,
        "paid": False,
        "rating": None,
        "review": None,
        **({"own": True} if worker_chat and cust_id == str(worker_chat) else {}),
        **({"test": True} if (old or {}).get("test") else {}),
    }
    storage.add("work_records", record)
    return record, "ok"


def generate_pdf_invoice(record: dict) -> Path:
    worker, upi_id = workers.current(), workers.upi_id()
    folder = INVOICES_DIR if workers.current_id() == workers.RAVI else INVOICES_DIR / workers.current_id()
    folder.mkdir(parents=True, exist_ok=True)
    worker_name = _pdf_text(worker["name"], "Your worker")
    amt = record["amount"]
    jid = record["job_id"]

    pdf_path = folder / f"INV-{jid}.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=A4)
    w, h = A4

    c.setFont("Helvetica-Bold", 20)
    c.drawString(50, h - 60, "SAATCHI VERIFIED WORK INVOICE")
    c.setFont("Helvetica", 11)
    ver_time = record["verified_at"] or _now()
    c.drawString(50, h - 82, f"Invoice No: INV-{jid}   |   Date: {ver_time}")
    c.line(50, h - 95, w - 50, h - 95)

    y = h - 130
    trade = _pdf_text(worker["trade"], "Worker")
    details = [
        ("Service Provider:", f"{worker_name} ({trade})"),
        ("Customer Name:", _pdf_text(record["customer_name"], "Customer")),
        ("Service Address:", _pdf_text(record["address"], "On-site")),
        ("Job ID:", f"{jid}  [VERIFIED BY CUSTOMER]"),
        ("Work Done:", _pdf_text(record["service"], _some_work())),
        ("Work Notes:", _pdf_text(record["notes"], "Work completed")),
    ]
    for label, val in details:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(50, y, label)
        c.setFont("Helvetica", 11)
        c.drawString(180, y, str(val))
        y -= 24

    c.line(50, y - 5, w - 50, y - 5)
    y -= 35
    c.setFont("Helvetica-Bold", 14)
    c.drawString(50, y, f"Total Labour Amount Due: {workers.money(amt)}")

    c.setFont("Helvetica", 10)
    if upi_id:
        qr_path = folder / f"QR-{jid}.png"
        qrcode.make(f"upi://pay?pa={quote(upi_id, safe='@')}&pn={quote(worker_name)}&am={amt}&cu=INR&tn={jid}").save(qr_path)
        c.drawString(50, y - 25, f"Pay via UPI ID: {upi_id}")
        c.drawString(50, y - 42, "Scan the QR code below using GPay / PhonePe / Paytm:")
        c.drawImage(str(qr_path), 50, y - 190, width=130, height=130)
    else:
        pay_to = _pdf_text(worker.get("pay_to"), "")
        for n, text in enumerate(textwrap.wrap(f"How to pay: {pay_to}", 95) if pay_to else [f"Please pay {worker_name} directly."]):
            c.drawString(50, y - 25 - 15 * n, text)

    c.setFont("Helvetica-Oblique", 9)
    c.drawString(50, 50, "Generated by Saatchi 24/7 AI Admin Agent - Verified Proof of Work")
    c.save()
    return pdf_path


def unpaid_records(chat_id: str = "") -> list[dict]:
    """Jobs the customer confirmed that are not paid yet, newest last. With chat_id, only that customer's."""
    return [r for r in load_records() if r.get("status") == "verified" and not r.get("paid")
            and (not chat_id or str(r["customer_chat_id"]) == str(chat_id))]


def mark_paid(job_id: str) -> dict | None:
    """Record the payment and wait for a rating. None if this job has no payment to record."""
    record = next((r for r in unpaid_records() if r["job_id"] == job_id), None)
    if not record or not storage.claim("work_records", job_id, "paid"):
        return None
    record.update(paid=True, status="awaiting_rating",
                  rating_asked_at=datetime.now(workers.tz()).isoformat(timespec="seconds"))
    try:
        storage.update("work_records", record)
    except Exception:
        storage.release("work_records", job_id, "paid")
        raise
    return record


def _bot_asked_since(record: dict) -> bool:
    """Did the bot ask the customer something in the chat after asking for this rating?"""
    asked_at = (record.get("rating_asked_at") or record.get("verified_at") or "").replace(" ", "T")
    customer = storage.get("customers", channels.from_address(record["customer_chat_id"])) or {}
    last = next((t for t in reversed(customer.get("turns", [])) if t["role"] == "assistant"), None)
    return bool(last and "?" in last["text"] and last.get("at", "") > asked_at)


def _newest(records: list[dict], status: str) -> dict | None:
    return next((r for r in reversed(records) if r.get("status") == status), None)


CONFIRM_WORDS = {"confirm", "yes confirm", "verified", "ok confirm"}


def waits_for(chat_id: str, text: str, is_paid: bool, job_id: str, sure: bool) -> bool:
    """Does the current worker wait for this answer about a finished job? sure: only a rating that cannot be anything else."""
    if is_paid:
        return any(not job_id or r["job_id"] == job_id for r in unpaid_records(chat_id))
    mine = [r for r in load_records() if str(r["customer_chat_id"]) == str(chat_id)]
    if text.strip().lower() in CONFIRM_WORDS:
        return _newest(mine, "awaiting_confirmation") is not None
    rated = _newest(mine, "awaiting_rating")
    return bool(rated and ratings.parse(text.strip(), answering_question=sure or _bot_asked_since(rated)))


def handle_customer_post_job_reply(chat_id: str, text: str) -> tuple[bool, str, Path | None]:
    clean = text.strip()
    low = clean.lower()
    records = load_records()
    user_recs = [r for r in records if str(r["customer_chat_id"]) == str(chat_id)]
    if not user_recs:
        return False, "", None

    # By status, not simply the last job: the worker may record a payment for an older one
    latest = _newest(user_recs, "awaiting_confirmation")
    if latest and low in CONFIRM_WORDS:
        jid, amt = latest["job_id"], latest["amount"]
        texts = _customer_texts(chat_id)  # before saving: if the database fails here, CONFIRM can be sent again
        latest["status"] = "verified"
        latest["verified_at"] = _now()
        storage.update("work_records", latest)
        pdf_path = generate_pdf_invoice(latest)
        return True, texts["verified"].format(job_id=jid, amount=workers.money(amt), pay_to=workers.pay_line(texts["pay_worker"])), pdf_path

    latest = _newest(user_recs, "awaiting_rating")
    if latest:
        rating = ratings.parse(clean, answering_question=_bot_asked_since(latest))
        if rating:
            texts = _customer_texts(chat_id)
            latest["rating"] = rating[0]
            latest["review"] = rating[1] or "Good work!"
            latest["status"] = "closed"
            storage.update("work_records", latest)
            stars = latest["rating"]
            worker_name = workers.current()["name"]
            return True, texts["rated"].format(stars=stars, worker=worker_name), None

    return False, "", None


def set_test(job_id: str, test: bool) -> bool:
    """Mark a job as a test, or as real again. Nothing is deleted. False when there is no such finished job."""
    return storage.change_if("work_records", job_id, {}, {"test": True} if test else {}, [] if test else ["test"])


def get_profile_stats() -> dict:
    """For the public profile, so without test jobs and without what the workers booked with themselves."""
    records = [r for r in load_records() if not r.get("test") and not r.get("own")]
    verified = [r for r in records if r.get("verified_at")]
    rated = [r for r in records if r.get("rating")]
    avg_rating = round(sum(r["rating"] for r in rated) / len(rated), 1) if rated else None
    return {
        "verified_count": len(verified),
        "avg_rating": avg_rating,
        "review_count": len(rated),
        "recent_reviews": rated[-5:][::-1],
    }