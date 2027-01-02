"""The workers Saatchi answers for, and which of them the code is acting for right now.

Everything that belongs to one worker (customers, bookings, work records, ...) is read and written inside

    with workers.acting_for(worker_id): ...

storage.py then gives out only that worker's documents. Outside of it storage refuses to work, so forgetting it is an error
and never a look into somebody else's data. A new thread starts outside.

Ravi, the sample worker, comes from data/worker.json and the environment variables. His data has no mark in the database,
exactly as it was saved before there were other workers. The others are documents in "workers":
{id, active, chat_id, upi_id, and the same fields as data/worker.json}. Those who joined since Saatchi is for every country also have
country (ISO code), timezone, lang (the language they joined in) and pay_to (how customers outside India pay them).
"""
import json
import math
import time
from zoneinfo import ZoneInfo

from . import config, countries, storage
from .storage import RAVI, acting_for  # noqa: F401, used as workers.acting_for


# Names of Saatchi's own pages, now or perhaps later: saatchi/<name> is a worker's page for every other name
RESERVED = set("""about account admin api app assets blog bot chat contact customer customers docs edit favicon find health help home index join
    login logout me new openapi pay payment payments privacy profile prices qr redoc register robots saatchi search settings sign-in sign-up
    signup sitemap static status support terms test w webhook whatsapp worker workers www""".split())


# Hours for one of each, when the worker said nothing else with /prices. What is not here takes 1
USUAL_HOURS = {
    "Switch replacement": 0.5, "Light fitting": 0.5, "Room painting": 8, "Door painting": 3, "Wall patch work": 2, "Door repair": 2, "Furniture assembly": 2,
    "AC installation": 3, "Wall plastering": 8, "Brick work": 8, "Crack repair": 2, "Floor tiles": 8, "Wall tiles": 8, "Tile repair": 2,
    "Gate repair": 2, "Grill work": 4, "Welding work": 2, "House cleaning": 4, "Water tank cleaning": 2,
}


def service_hours(service: dict) -> float:
    """For one. service: {label, hours if the worker set them}, of a sign-up or a rate card."""
    return service.get("hours") or USUAL_HOURS.get(service["label"], 1)


def job_hours(worker: dict, items: list[dict] | None, said: float = 1) -> float:
    """How long the worker is busy, in whole hours: [{service_key, quantity}] by the rate card, or longer when somebody said so.
    At most one working day, because a booking is on one day."""
    card = worker["rate_card"]
    total = sum(service_hours(card[i["service_key"]]) * int(i["quantity"]) for i in items or [] if i.get("service_key") in card)
    start, end = (int(t[:2]) * 60 + int(t[3:]) for t in (worker["working_hours"]["start"], worker["working_hours"]["end"]))
    return float(min(max(math.ceil(total), said, 1), max((end - start) // 60, 1)))


def trades(worker: dict) -> list[str]:
    """Every kind of work they do. worker["trade"] is the same as one text."""
    return worker.get("trades") or [worker["trade"]]


def current_id() -> str:
    return storage.scope()


def profile(worker_id: str) -> dict:
    """Name, trade, rate card, hours and so on of one worker."""
    if worker_id == RAVI:
        return {"id": RAVI, **json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))}
    worker = storage.get("workers", worker_id)
    if not worker:
        raise LookupError("no such worker")
    return worker


def current() -> dict:
    return profile(current_id())


def active_ids() -> list[str]:
    """Everybody whose reminders, alerts and summaries must go out."""
    return [RAVI, *(w["id"] for w in storage.all_docs("workers") if w.get("active") is True and w["id"] != RAVI)]


def chat_id(ravi: str) -> str:
    """The Telegram account of the current worker, '' without one. ravi: WORKER_CHAT_ID, which is only for Ravi."""
    return ravi if current_id() == RAVI else str(current().get("chat_id") or "")


def upi_id() -> str:
    """Where customers pay the current worker, '' without one. Never somebody else's: the money would go to them."""
    return config.UPI_ID if current_id() == RAVI else config.valid_upi_id(current().get("upi_id") or "")


# --- Where the worker is ---------------------------------------------------------------------------------------------

_KEEP = 60  # seconds. Asked for many times in one turn, and it almost never changes
_places: dict[str, tuple[float, dict]] = {}


def forget_place(worker_id: str = "") -> None:
    """After a change. '' for everybody."""
    _places.pop(worker_id, None) if worker_id else _places.clear()


def _place() -> dict:
    """{country, timezone, lang} of the current worker."""
    worker_id = current_id()
    at, found = _places.get(worker_id, (0, None))
    if found is None or time.monotonic() - at > _KEEP:
        try:
            worker = {} if worker_id == RAVI else profile(worker_id)  # the sample is from India
        except LookupError:  # no such worker any more
            worker = {}
        found = {"country": worker.get("country") or countries.INDIA, "timezone": worker.get("timezone") or config.TIMEZONE, "lang": worker.get("lang") or ""}
        _places[worker_id] = time.monotonic(), found
    return found


def country() -> str:
    """ISO code"""
    return _place()["country"]


def in_india() -> bool:
    """Also True where no worker is known, e.g. because the database does not answer: then everything is as it always was."""
    try:
        return country() == countries.INDIA
    except Exception:
        return True


def tz() -> ZoneInfo:
    """The clock of the current worker. Saatchi's own where the code acts for nobody."""
    try:
        return ZoneInfo(_place()["timezone"])
    except storage.NoWorker:
        return ZoneInfo(config.TIMEZONE)


def money(amount) -> str:
    """'Rs. 700', '£45'"""
    return countries.money(country(), amount)


def money_short(amount) -> str:
    """'₹700', '£45'"""
    return countries.money(country(), amount, short=True)


def pay_line(direct: str) -> str:
    """How to pay the current worker, for a message. direct: the sentence when they said nothing about it."""
    if upi_id():
        return f"UPI ID: {upi_id()}"
    return current().get("pay_to") or direct


def english() -> bool:
    """Which language the worker gets: Tanglish for who joined in Tamil or Tanglish, and for everybody from before this was saved."""
    return _place()["lang"] in ("english", "hindi")


def reads() -> str:
    """The language they chose when joining, for what a customer writes to them."""
    return _place()["lang"] or "tanglish"


def say(tanglish: str, in_english: str) -> str:
    """A text for the worker."""
    return in_english if english() else tanglish


def language_of_worker() -> str:
    """For texts that exist in every language."""
    return "english" if english() else "tanglish"


def for_each(act) -> None:
    """act() once for every active worker. A problem with one never stops the others."""
    for worker_id in active_ids():
        try:
            with acting_for(worker_id):
                act()
        except Exception as e:
            print("Worker", worker_id, "failed:", type(e).__name__)
