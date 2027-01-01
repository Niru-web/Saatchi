"""Customer memory: one record per customer. channels.py explains the key.

See storage.py for where the records are kept.
"""
import threading
import weakref
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config, storage

_TZ = ZoneInfo(config.TIMEZONE)


_locks = weakref.WeakValueDictionary()  # a lock is gone when nobody holds it
_locks_guard = threading.Lock()


def customer_lock(customer_id: str):
    """Hold this from loading a customer's record until saving it. Telegram and the website run side by side, and
    without it the later save would undo the earlier one."""
    customer_id = f"{storage.scope()}/{customer_id}"  # the same person can be a customer of two workers
    with _locks_guard:
        lock = _locks.get(customer_id)
        if lock is None:
            lock = _locks[customer_id] = threading.RLock()
        return lock


def _now() -> str:
    return datetime.now(_TZ).isoformat(timespec="seconds")


def _empty_record(phone: str) -> dict:
    return {
        "_id": phone,
        "name": None,
        "address": None,
        "language": None,      # chosen with /start or /language, see language.py
        "first_seen": _now(),
        "last_contact": None,
        "jobs": [],            # past and upcoming bookings
        "notes": [],           # facts the agent learned about this customer
        "preferences": [],     # e.g. "prefers Tamil", "only weekends"
        "open_tickets": [],    # things waiting on the worker
        "turns": [],           # recent conversation, newest last
    }


class CustomerMemory:
    def load(self, phone: str) -> dict:
        """Called at the start of every turn."""
        return storage.get("customers", phone) or _empty_record(phone)

    def save(self, record: dict) -> None:
        record["last_contact"] = _now()
        record["turns"] = record["turns"][-config.RECENT_TURNS * 2:]
        storage.add("customers", record)

    @staticmethod
    def add_turn(record: dict, role: str, text: str) -> None:
        record["turns"].append({"role": role, "text": text, "at": _now()})
