"""The parts of an address: joined to one line from the website's form, and what is missing in a typed one.

record["address_missing"] = {address, booking, at}: the customer was asked once for the door number or area.
"""
import difflib
import re
from datetime import datetime, timedelta

from . import address_check, language, workers

VALID_FOR = timedelta(days=1)

PARTS = ("door", "building", "street", "area", "landmark", "pin")  # in this order in the saved line
REQUIRED = ("door", "street", "area")

_ASK = {  # text, door, area, what stands between the two
    language.ENGLISH: ("Please also send your {parts}, so that {worker} can find the place. Nothing is booked yet.",
                       "door or flat number", "area", " and "),
    language.TANGLISH: ("{worker} sariyaana idathukku vara, unga {parts} anuppunga. Innum book aagala.",
                        "door / flat number-um", "area peyarum", " "),
    language.TAMIL: ("{worker} சரியான இடத்திற்கு வர, உங்கள் {parts} அனுப்புங்கள். இன்னும் புக் ஆகவில்லை.",
                     "கதவு அல்லது ஃபிளாட் எண்ணையும்", "பகுதியின் பெயரையும்", " "),
    language.HINDI: ("{worker} सही जगह पहुँच सकें, इसके लिए {parts} भी भेजिए। अभी बुकिंग नहीं हुई है।",
                     "घर या फ्लैट नंबर", "इलाके का नाम", " और "),
}

_STREET = r"(?:street|st|road|rd|salai|cross|lane|avenue|ave|main|theru|marg|gali)"
_NO_AREA = re.compile(rf"\b{_STREET}$|^(?:near|opp|opposite|behind|beside|next to)\b"
                      r"|\b(?:apartments?|apts?|flats?|towers?|building|floor|house|home|door|no)$|^(?:tamil ?nadu|india)$", re.IGNORECASE)


def clean(part: str) -> str:
    """One line without commas at the ends: they stand between the parts."""
    return address_check.tidy("".join(c if c.isprintable() else " " for c in part)).strip(" ,")


def problem(parts: dict) -> str:
    """The first part that is missing or wrong, '' when all is well. parts: cleaned"""
    empty = next((p for p in REQUIRED if not any(c.isalnum() for c in parts[p])), "")
    pin = parts["pin"].replace(" ", "")
    good = r"[1-9][0-9]{5}" if workers.in_india() else r"[A-Za-z0-9-]{2,10}"
    return empty or ("pin" if pin and not re.fullmatch(good, pin) else "")


def join(parts: dict) -> str:
    """'A-11, Premier Mills, Gandhi Street, Velachery'"""
    return ", ".join(p for p in ({**parts, "pin": parts["pin"].replace(" ", "" if workers.in_india() else " ")}[k] for k in PARTS) if p)


def missing(address: str, worker: dict) -> list[str]:
    """"door" and "area", when a typed address does not seem to have them. When in doubt nothing is missing."""
    found = []
    rest = address_check.tidy(address)
    if workers.in_india():
        rest = re.sub(r"\b[1-9]\d{2} ?\d{3}\b", "", rest)  # the PIN code
    numbers = re.sub(r"\d+ ?(?:st|nd|rd|th)\b", "", rest, flags=re.IGNORECASE)  # "2nd Street" is no door number
    if not re.search(r"\d", numbers) and not re.search(r"\b(?:flat|door|plot|house|block|villa)\s*(?:no\b\.?)?[\s:-]*[a-z]\b", numbers, re.IGNORECASE):
        found.append("door")
    places, _, city = worker["area"].partition("(")
    known = [a.strip().lower() for a in places.replace(" and ", ",").split(",") if a.strip()]
    words = re.findall(r"[^\W\d_]+", rest.lower())
    if any(a in rest.lower() or difflib.get_close_matches(a, words, 1, 0.8) for a in known):
        return found
    parts = [p.strip(" .-") for p in re.sub(rf"\b({_STREET})\b\.?", r"\1,", rest, flags=re.IGNORECASE).split(",")]
    if not any(p and not re.search(r"\d", p) and re.search(r"[^\W\d_]", p) and not _NO_AREA.search(p)
               and p.lower() != city.strip(" )").lower() for p in parts):
        found.append("area")
    return found


def current(record: dict) -> dict | None:
    asked = record.get("address_missing")
    return asked if asked and datetime.fromisoformat(asked["at"]) > datetime.now(workers.tz()) - VALID_FOR else None


def ask(record: dict, address: str, booking: dict, parts: list[str], lang: str, worker_name: str) -> str:
    record["address_missing"] = {"address": address, "booking": booking, "at": datetime.now(workers.tz()).isoformat(timespec="seconds")}
    text, door, area, between = _ASK[lang]
    return text.format(parts=between.join({"door": door, "area": area}[p] for p in parts), worker=worker_name)


def memory_line(record: dict) -> str:
    """What the AI model must know while the booking waits for the rest of the address."""
    asked = current(record)
    if not asked:
        return ""
    b = asked["booking"]
    return (f"NOT BOOKED YET: {b['service']}, {b['date']} {language.clock(b['start_time'])}, duration_hours {b['duration_hours']}. The customer was "
            f"asked for the missing part of the address. So far it is: {asked['address'] or 'nothing'}. When they answer, put both together into one "
            "address and call book_job. Do not ask for a part of the address again.")
