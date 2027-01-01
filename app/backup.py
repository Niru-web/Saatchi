"""A copy of the whole database, once a day, as a file in the admin's private Telegram chat. The free Atlas plan makes none.

It holds customers' names, numbers and addresses, so it goes nowhere else: not to GitHub, and never to a group.
restore_backup.py puts missing documents back. Only for MongoDB; the JSON files of a laptop are not copied.
"""
import gzip
import time
from datetime import datetime, time as clock, timedelta
from zoneinfo import ZoneInfo

from bson import json_util

from . import alerts, config, storage

_TZ = ZoneInfo(config.TIMEZONE)
AT = clock(21, 0)
MAX_BYTES = 45_000_000  # Telegram takes 50 MB from a bot
TRY_AGAIN = 10 * 60
_last_try = float("-inf")


def make() -> tuple[bytes, dict] | None:
    """(file, {collection: number of documents}), None without MongoDB."""
    docs = storage.snapshot()
    if docs is None:
        return None
    body = json_util.dumps({"made_at": datetime.now(_TZ).isoformat(timespec="seconds"), "collections": docs}, ensure_ascii=False)
    return gzip.compress(body.encode()), {name: len(d) for name, d in docs.items()}


def read(file: bytes) -> dict:
    return json_util.loads(gzip.decompress(file).decode())


def send_now(send_file, chat_id: str) -> bool:
    """send_file(chat_id, name, bytes, mime type, caption). Raises when it did not arrive. False: there is nothing to copy."""
    if not chat_id or chat_id.startswith("-"):
        raise RuntimeError("no private admin chat")
    made = make()
    if made is None:
        return False
    file, counts = made
    if len(file) > MAX_BYTES:
        raise RuntimeError("the backup is too big for Telegram")
    now = datetime.now(_TZ)
    answer = send_file(chat_id, f"saatchi-backup-{now:%Y-%m-%d-%H%M}.json.gz", file, "application/gzip",
                       f"💾 Saatchi backup, {now.day} {now:%B %Y}\nCustomers: {counts['customers']}, bookings: {counts['calendar']}, invoices: {counts['work_records']}\n\n"
                       "Idhula customers details irukku. Yaarukkum forward pannaadheenga.")
    if not answer.get("ok"):
        raise RuntimeError("Telegram did not accept the backup")
    return True


def send_due(send_file, chat_id: str, now: datetime | None = None) -> bool:
    """Once a day after AT, or later when the server was not running then. Two servers never both send it."""
    global _last_try
    if not config.MONGODB_URI or not chat_id or time.monotonic() - _last_try < TRY_AGAIN:
        return False
    now = now or datetime.now(_TZ)
    due = datetime.combine(now.date(), AT, _TZ)
    due = (due if now >= due else due - timedelta(days=1)).isoformat()
    storage.create("system", {"id": "backup"})
    last = (storage.get("system", "backup") or {}).get("for")
    if last and last >= due or not storage.change_if("system", "backup", {"for": last}, {"for": due}):
        return False
    try:
        return send_now(send_file, chat_id)
    except Exception as e:
        _last_try = time.monotonic()
        storage.change_if("system", "backup", {"for": due}, {"for": last})
        print("Backup failed:", type(e).__name__)
        alerts.problem("backup", f"Innaikku backup anuppa mudiyala ({type(e).__name__}). 10 nimishathula thirumba try pannuven.")
        return False
