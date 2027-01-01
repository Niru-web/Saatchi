"""Tells the admin on Telegram when Saatchi has a problem, and says on /health/bot whether it is working.

Somebody outside must ask /health/bot too (.github/workflows/watch.yml does): a server that is down cannot send a message.
In memory: when a part was last seen working. In "system": {id: "heartbeat", at}, to know after a start how long nobody answered.
"""
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import config, storage

_TZ = ZoneInfo(config.TIMEZONE)
TELEGRAM, REMINDERS = "telegram", "reminders"
LATE = {TELEGRAM: 5 * 60, REMINDERS: 15 * 60}  # seconds without a sign. During a redeploy two servers disturb each other for a moment
REPEAT = 6 * 3600  # the same problem is told again after this time
AI_FAILURES, AI_SECONDS = 3, 30 * 60  # one failure can be a bad moment
DOWN = timedelta(minutes=15)

send = None  # function(text), set by main.py. It raises when Telegram did not accept the message
_lock = threading.Lock()
_seen: dict[str, float] = {}
_told: dict[str, float] = {}
_failures = defaultdict(deque)


def beat(part: str) -> None:
    """This part is working right now."""
    _seen[part] = time.monotonic()


def working(part: str) -> bool:
    return time.monotonic() - _seen.get(part, float("-inf")) < LATE[part]


def health() -> dict:
    """True and False only: everybody can open it."""
    parts = {part: working(part) for part in LATE}
    parts["database"] = bool(storage.status()["connected"])
    return {"ok": all(parts.values()), **parts}


def tell(text: str) -> bool:
    """True only when the admin really got it."""
    if not send:
        return False
    try:
        send(text)
        return True
    except Exception as e:
        print("Telling the admin failed:", type(e).__name__)
        return False


def problem(kind: str, text: str) -> None:
    """Like tell(), but the same kind of problem only once in REPEAT seconds."""
    now = time.monotonic()
    with _lock:
        if now - _told.get(kind, float("-inf")) < REPEAT:
            return
        _told[kind] = now
    if not tell(f"🚨 SAATCHI PROBLEM\n\n{text}"):
        _told.pop(kind, None)


def ai_failed(code) -> None:
    """The AI model gave no answer. Customers' messages go to the worker meanwhile, see agent.py."""
    now = time.monotonic()
    with _lock:
        times = _failures["ai"]
        times.append(now)
        while now - times[0] > AI_SECONDS:
            times.popleft()
        if len(times) < AI_FAILURES:
            return
    why = {429: "free limit mudinjirukku. Adikkadi vandhaa Gemini paid plan venum", 400: "key illa request thappu", 401: "key velai seiyala",
           403: "key velai seiyala"}.get(code, "Google pakkam problem-aa irukkalaam")
    problem("ai", f"Gemini AI badhil tharala ({code or 'no connection'}): {why}.\n\nCustomers ezhudhuradhu worker-kitta poguthu, website price list booking velai seiyum.")


def check() -> None:
    """Called every minute by caretaker.py."""
    if not working(TELEGRAM):
        problem("telegram", "Telegram bot messages edukkala. Render-la Logs paarunga.")
    if not working(REMINDERS):
        problem("reminders", "Reminders velai seiyala. Render-la Manual Deploy > Restart service pannunga.")
    status = storage.status()
    if not status["connected"]:
        problem("database", f"Database (MongoDB Atlas) connect aagala ({status.get('error')}). cloud.mongodb.com-la Cluster0 \"Paused\"-aa nu paarunga.")
    elif working(TELEGRAM):
        now = datetime.now(_TZ).isoformat(timespec="seconds")
        storage.create("system", {"id": "heartbeat"})
        storage.change_if("system", "heartbeat", {}, {"at": now})


def tell_if_it_was_down() -> None:
    """Once after every start, before the first check()."""
    last = (storage.get("system", "heartbeat") or {}).get("at")
    now = datetime.now(_TZ)
    if last and now - datetime.fromisoformat(last) > DOWN:
        since = datetime.fromisoformat(last).astimezone(_TZ)
        tell(f"⚠️ Saatchi {since:%d %b, %I:%M %p} mudhal {now:%d %b, %I:%M %p} varai velai seiyala. Ippo thirumba odudhu. "
             "Andha neram vandha Telegram messages-ku ippo badhil pogum.")
