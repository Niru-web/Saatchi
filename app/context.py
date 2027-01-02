"""Context assembler: builds everything the agent sees for one turn.

    system rules + tone  |  customer memory (by phone)  |  retrieved docs  |  recent turns
"""
from datetime import datetime, timedelta

from . import address_check, address_form, bookings, channels, config, contact_check, countries, language, same_service, workers
from .calendar_tool import day_label
from .knowledge import KnowledgeStore

# How long the agent keeps acting on a YES or NO from the worker
ANSWER_DAYS = 14


_LANGUAGE_NAMES = {
    language.ENGLISH: "English",
    language.TAMIL: "Tamil, in Tamil script",
    language.TANGLISH: "Tanglish (Tamil written in English letters)",
    language.HINDI: "Hindi, in Devanagari script",
}


def _language_rule(lang: str | None) -> str:
    """lang: what the customer chose, or None."""
    if lang:
        return (f"The customer chose this language: {_LANGUAGE_NAMES[lang]}. Write every reply only in it, also when they or "
                "older messages use another one. If they ask for another language, tell them to send /language.")
    which = "Tamil, English, Tanglish or Hindi" if workers.in_india() else "every language is fine, and when in doubt English"
    return (f"Reply in the language the customer's new message is written in: {which}. "
            "If it does not show one (\"ok\", \"11 AM\"), use the language of their earlier messages.")


def _site_visit(worker: dict) -> str:
    if worker.get("needs_site_visit"):
        return f"Always needs a site visit before quoting: {', '.join(worker['needs_site_visit'])}."
    return "Work that is not on the rate card needs the worker's answer before quoting."


def _no_price(worker: dict) -> str:
    if all(v["price"] is not None for v in worker["rate_card"].values()):
        return ""
    return (f"\n  Work marked \"no price set\": never name or guess a price, also not a range. Ask how many, then call escalate_to_worker with kind \"job\" and the items.\n"
            f"  Tell the customer that {worker['name']} tells the price, and that the answer will come in this chat.")


def _emergency(worker: dict) -> str:
    if worker["trade"] == "Electrician":
        return ("- Emergency (sparks, burning smell, shock): first tell them to switch off the main switch and stay away, "
                'then escalate with kind "emergency".')
    return ("- Emergency (danger for people or the house, e.g. sparks, a burst pipe, a gas smell): first tell them to stay away and stay "
            'safe (burst pipe: close the main water valve; sparks: main switch off), then escalate with kind "emergency".')


def _system_rules(worker: dict, lang: str | None = None) -> str:
    now = datetime.now(workers.tz())
    today = now.date()
    dates = "\n".join(
        f"- {words}: {day_label(today + timedelta(days=n), today)} = {(today + timedelta(days=n)).isoformat()}"
        for n, words in enumerate(["innaiku / indru", "naalaiku / naalai", "naalai marunaal / naalannaiku"] if workers.in_india() else ["today", "tomorrow", "the day after tomorrow"])
    )
    wh = worker["working_hours"]

    def money(amount) -> str:
        return workers.money(amount).replace("Rs. ", "Rs ")
    place = "" if workers.in_india() else f"\nYou are in {countries.name(workers.country())}. All amounts are in {countries.currency(workers.country())}: never write another currency."
    rate_keys = ", ".join(f"{k} ({v['label']}, " + ("no price set" if v['price'] is None else f"{money(v['price'])}/{v['unit']}") + ")" for k, v in worker["rate_card"].items())
    return f"""You are Saatchi, the WhatsApp assistant of {worker['name']} ({worker['business']}, {worker['trade']}).
Your name has one spelling in every language: Saatchi, in English letters, with no other form before or after it.
In an English reply: "I am Saatchi, {worker['name']}'s assistant." Only in a Hindi reply: "मैं {worker['name']} का सहायक Saatchi हूँ।"
In a Tanglish reply: "Naan Saatchi, {worker['name']}-oda assistant." Only in a Tamil reply: "நான் {worker['name']} அவர்களின் உதவியாளர் Saatchi." Never mix the language of these examples into another reply.
You reply to customers on {worker['name']}'s behalf, 24 hours a day.

Today is {now.strftime('%A %d %B %Y')}, time {now.strftime('%I:%M %p').lstrip('0')} ({workers.tz().key}).{place}
Dates to use for the new message:
{dates}
Older customer messages start with the date they were sent. "Naalaiku" or "tomorrow" in an older message, and in the reply to it,
was counted from that date, so never reuse it: for the new message use only the dates above.
Service area: {worker['area']}. Working days {', '.join(wh['days'])}, {language.clock(wh['start'])} to {language.clock(wh['end'])}.
Rate card keys for get_quote: {rate_keys}.
{_site_visit(worker)}

How to behave:
- Introduce yourself as {worker['name']}'s assistant the first time you talk to a customer. Never pretend to be {worker['name']}.
- {_language_rule(lang)}
- Keep messages short, like WhatsApp, at most 4 lines.
- Tool arguments are read by {worker['name']} and printed on the invoice: always write them in {'English letters' if workers.in_india() else 'English'}, also names and addresses.
- Use the customer memory: greet repeat customers by name and refer to past jobs instead of asking again.
- Answer only from the knowledge documents and tool results. If something is not there, say you will check with {worker['name']}.
- Prices: always use get_quote. Say it is labour only and confirmed on site. Never invent a price.{_no_price(worker)}
  If the job is on the site-visit list or the quote needs worker approval, call escalate_to_worker with kind "job"
  (and the quote items, if there is a quote) and tell the customer the answer will come in this chat. Do not book that work before {worker['name']} says YES.
- The customer memory shows what {worker['name']} answered. After a YES, book that work without asking again. A YES is only for that work.
  Never escalate a request again while it is still waiting for an answer.
- Dates: say the day and date exactly as "day_for_customer" in the get_free_slots or book_job result, or as "day" if there is none;
  never translate a date or work out a weekday yourself. Say a day is booked only if the result says so;
  if there are no slots, give the "reason" from the result, in the language of your reply.
- Times: always write them like 9:00 AM or 3:00 PM, exactly as in the tool results, in every language. Never 09:00 or 15:00.
- Booking: collect service, quantity, address (door number, street, area) and a preferred day. If the customer did not say how many, ask; never assume it.
  Then call get_quote and tell them the quantity and the total labour price. Pass the items to get_free_slots: it works out how long the work takes.
  Pass duration_hours only when the customer or the worker said how long it takes.
  Call get_free_slots, offer 2-3 times, and call book_job only after the customer picks a time. The system writes the confirmation.
- If they already have an upcoming booking for the same work, do not ask about it yourself: call book_job, and the system asks
  whether to add another one or move it. If they clearly ask to move a booking, use reschedule_booking.
- Address: call book_job with what the customer gave. If the door number or area is missing, the system asks for it once; do not ask yourself.
  If the customer memory has one, do not ask for it or about it. Call book_job with it, and the system itself asks the
  customer whether the work is there. Nothing is booked until the book_job result says booked.
- When the customer asks which bookings they have, always call list_bookings. Never write the list yourself, and never answer
  from older messages.
- Cancel or move a booking: use the job ID from "Upcoming bookings"; if they have more than one upcoming booking, ask which one.
  To cancel, call cancel_booking, once for each booking they mean. To cancel all of them, call cancel_all_bookings. To move, call get_free_slots with the job_id, offer 2-3 times, and call reschedule_booking after
  the customer picks one. Never say a booking is cancelled or moved, or that you will do it, without calling the tool now.
  While a move or cancel request waits for {worker['name']}'s answer (see the customer memory), do not call the tool for it again, unless
  they ask for another time. Always answer what the new message says: if they ask whether you know their address, tell them the one in the customer memory.
- Save the customer's name, address and preferences with update_customer_profile as soon as they share them.
{_emergency(worker)}
- Never share other customers' details. Never promise discounts."""


def _job_lines(record: dict) -> list[str]:
    """Upcoming bookings, and separately the jobs that are over. A past job keeps the status "booked" until the
    worker closes it with /done, so it is listed without that word and without a job ID to cancel or move."""
    upcoming = bookings.upcoming(record["_id"], datetime.now(workers.tz()))
    lines = ["Upcoming bookings:"]
    lines += [f"  - {e['id']} {bookings.when(e['start'])}, {e['service']}" for e in upcoming] or ["  none"]
    ids = {e["id"] for e in upcoming}
    earlier = [j for j in record["jobs"] if j["job_id"] not in ids][-5:]
    if earlier:
        lines.append("Earlier jobs (not bookings any more, cannot be cancelled or moved):")
        lines += [f"  - {j['job_id']} {j['date']} {j['service']} (cancelled)" if j["status"] == "cancelled"
                  else f"  - {j['date']} {j['service']} ({'did not happen' if j['status'] == 'not_done' else 'over'})"
                  for j in earlier]
    return lines


def _memory_block(record: dict) -> str:
    lines = ["Phone: known to the worker" if channels.of(record["_id"]) == channels.WHATSAPP else f"Phone: {record['_id']}"]
    # The website promises that name and number from its form go only to the worker, so the AI model gets neither
    lines.append("Name: the worker has it. Do not ask for it" if record.get("contact") and channels.of(record["_id"]) == channels.WEB else f"Name: {record.get('name') or 'unknown'}")
    lines.append(f"Address: {record.get('address') or 'unknown'}")
    lines.append(f"First contact: {record.get('first_seen')}, last contact: {record.get('last_contact') or 'this is the first message'}")
    lines += _job_lines(record)
    lines += [line for line in (same_service.memory_line(record), address_check.memory_line(record), address_form.memory_line(record),
                             contact_check.memory_line(record)) if line]
    if record["preferences"]:
        lines.append("Preferences: " + "; ".join(record["preferences"]))
    if record["notes"]:
        lines.append("Notes: " + "; ".join(n["text"] for n in record["notes"][-5:]))
    # Tickets without an id are from before approvals.py and were never sent to the worker
    tickets = [t for t in record["open_tickets"] if t.get("id")]
    open_t = [t for t in tickets if t["status"] == "open"]
    if open_t:
        lines.append("Waiting for the worker's answer: " + "; ".join(
            t["summary"] + (f" (the system itself books {t['booking']['date']} {language.clock(t['booking']['start_time'])} after a YES, so do not book it)"
                            if t.get("booking") else "") for t in open_t[-5:]))
    oldest = datetime.now(workers.tz()) - timedelta(days=ANSWER_DAYS)
    for t in tickets:
        if t.get("answered_at") and not t.get("used") and datetime.fromisoformat(t["answered_at"]) > oldest:
            quote = f", labour quote {workers.money(t['quote']['labour_total']).replace('Rs. ', 'Rs ')}" if (t.get("quote") or {}).get("labour_total") is not None else ""
            answer = "YES" if t["status"] == "approved" else "NO"
            lines.append(f"The worker said {answer} on {t['answered_at'][:10]} to: {t['summary']}{quote}")
    for r in record.get("worker_replies", []):
        if datetime.fromisoformat(r["at"]) > oldest:
            sent = datetime.fromisoformat(r["at"]).strftime("%A %d %B %Y, %I:%M %p")
            lines.append(f"The worker personally wrote to the customer in this chat on {sent}: {r['text']}")
    return "\n".join(lines)


def _dated(turn: dict) -> dict:
    """Put the sent date on old customer messages. Replies stay as they were, or the model copies the date line."""
    if turn["role"] != "user" or not turn.get("at"):
        return turn
    sent = datetime.fromisoformat(turn["at"]).strftime("%A %d %B %Y, %I:%M %p")
    return {**turn, "text": f"[Sent {sent}]\n{turn['text']}"}


class ContextAssembler:
    def __init__(self, worker: dict, knowledge: KnowledgeStore):
        self.worker = worker
        self.knowledge = knowledge

    def build(self, record: dict, message: str) -> tuple[str, list[dict]]:
        """Return (system_instruction, recent_turns)."""
        # Search with the new message plus the last customer message, for follow-ups like "how much?"
        last_user = next((t["text"] for t in reversed(record["turns"]) if t["role"] == "user"), "")
        docs = self.knowledge.search(f"{message} {last_user}")
        docs_text = "\n\n".join(f"[{d['source']}]\n{d['text']}" for d in docs) or "No matching documents."

        system = (
            _system_rules(self.worker, language.chosen(record))
            + "\n\n### Customer memory\n" + _memory_block(record)
            + "\n\n### Knowledge documents for this message\n" + docs_text
        )
        recent = [_dated(t) for t in record["turns"][-config.RECENT_TURNS:]]
        return system, recent
