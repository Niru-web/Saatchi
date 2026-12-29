"""Customer memory: one record per customer, keyed by E.164 phone number.

Uses MongoDB when MONGODB_URI is set, otherwise a local JSON file (good for development).
"""
import json
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config

_TZ = ZoneInfo(config.TIMEZONE)


def _now() -> str:
    return datetime.now(_TZ).isoformat(timespec="seconds")


def _empty_record(phone: str) -> dict:
    return {
        "_id": phone,
        "name": None,
        "address": None,
        "first_seen": _now(),
        "last_contact": None,
        "jobs": [],            # past and upcoming bookings
        "notes": [],           # facts the agent learned about this customer
        "preferences": [],     # e.g. "prefers Tamil", "only weekends"
        "open_tickets": [],    # things waiting on the worker
        "turns": [],           # recent conversation, newest last
    }


class _JsonBackend:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        if not self.path.exists():
            self.path.write_text("{}", encoding="utf-8")

    def _load(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8") or "{}")

    def get(self, phone):
        with self.lock:
            return self._load().get(phone)

    def save(self, record):
        with self.lock:
            data = self._load()
            data[record["_id"]] = record
            self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


class _MongoBackend:
    def __init__(self, uri):
        from pymongo import MongoClient
        self.col = MongoClient(uri)["saatchi"]["customers"]

    def get(self, phone):
        return self.col.find_one({"_id": phone})

    def save(self, record):
        self.col.replace_one({"_id": record["_id"]}, record, upsert=True)


class CustomerMemory:
    def __init__(self):
        if config.MONGODB_URI:
            self.backend = _MongoBackend(config.MONGODB_URI)
        else:
            self.backend = _JsonBackend(config.DATA_DIR / "customers.json")

    def load(self, phone: str) -> dict:
        """Called at the start of every turn."""
        return self.backend.get(phone) or _empty_record(phone)

    def save(self, record: dict) -> None:
        record["last_contact"] = _now()
        record["turns"] = record["turns"][-config.RECENT_TURNS * 2:]
        self.backend.save(record)

    @staticmethod
    def add_turn(record: dict, role: str, text: str) -> None:
        record["turns"].append({"role": role, "text": text, "at": _now()})
