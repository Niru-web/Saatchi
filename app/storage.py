"""Storage for customers, bookings, work records and the worker inbox.

Uses MongoDB when MONGODB_URI is set, otherwise the JSON files in data/ (good for development).
The first time a MongoDB database is used, the JSON files are copied into it once.

Every document belongs to one worker, except those in GLOBAL. acting_for() says whose documents are used; see workers.py.
Ravi's keep the keys they always had and have no mark. Another worker's have "_w" and the key "<worker>/<key>" in MongoDB,
and their own folder with JSON files. Every query asks for the mark too, so a key alone never opens another worker's document.
"""
import contextlib
import contextvars
import json
import re
import threading
import time

from . import config

# collection -> (JSON file, field that identifies one document)
COLLECTIONS = {
    "customers": ("customers.json", "_id"),
    "calendar": ("calendar.json", "id"),
    "work_records": ("work_records.json", "job_id"),
    "worker_inbox": ("worker_inbox.json", "id"),
    "worker_days": ("worker_days.json", "date"),  # leave days, the morning summary that was sent, taken times
    "worker_replies": ("worker_replies.json", "id"),  # the worker's answers to customers, see worker_reply.py
    "work_drafts": ("work_drafts.json", "id"),  # what the worker said about a finished job, see work_entry.py
    "web_chats": ("web_chats.json", "id"),  # what a website customer sees, see web_chat.py
    "workers": ("workers.json", "id"),  # everybody except Ravi, see workers.py
    "signups": ("signups.json", "id"),  # people who want to join, see signup.py
    "join_forms": ("join_forms.json", "id"),  # the sign-up form of the website, until Telegram is connected, see join_page.py
    "system": ("system.json", "id"),  # the last backup and the last sign of life, see backup.py and alerts.py
    "people": ("people.json", "id"),  # whose customer somebody is on Telegram, see routing.py
}
GLOBAL = {"workers", "signups", "join_forms", "people", "system"}  # not inside one worker's data
RAVI = "ravi"

_scope = contextvars.ContextVar("worker")
outside = None  # whose data is used outside acting_for(). None: nobody's. Only tests set it


class NoWorker(RuntimeError):
    """Data was asked for without saying whose."""


@contextlib.contextmanager
def acting_for(worker_id: str):
    """Everything in this block uses only this worker's data."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,39}", worker_id):  # it becomes part of keys and folder names
        raise ValueError("not a worker ID")
    token = _scope.set(worker_id)
    try:
        yield
    finally:
        _scope.reset(token)


def scope() -> str:
    """The worker whose data is used now."""
    worker_id = _scope.get(outside)
    if not worker_id:
        raise NoWorker("use workers.acting_for()")
    return worker_id

DB_NAME = "saatchi"
TIMEOUT_MS = 5000

_lock = threading.RLock()


class _JsonBackend:
    """customers.json is {phone: record}; the other files are lists, newest last."""

    def _path(self, name):
        file = COLLECTIONS[name][0]
        if name in GLOBAL or scope() == RAVI:
            return config.DATA_DIR / file
        return config.DATA_DIR / "workers" / scope() / file

    def all(self, name) -> list[dict]:
        path = self._path(name)
        with _lock:  # not while another thread is writing the file
            if not path.exists():
                return []
            data = json.loads(path.read_text(encoding="utf-8") or "[]")
        return list(data.values()) if isinstance(data, dict) else data

    def _write(self, name, docs):
        data = {d["_id"]: d for d in docs} if name == "customers" else docs
        path = self._path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def get(self, name, key):
        field = COLLECTIONS[name][1]
        return next((d for d in self.all(name) if d.get(field) == key), None)

    def add(self, name, doc):
        field = COLLECTIONS[name][1]
        with _lock:
            docs = [d for d in self.all(name) if d.get(field) != doc[field]]
            self._write(name, docs + [doc])

    def update(self, name, doc):
        field = COLLECTIONS[name][1]
        with _lock:
            docs = [doc if d.get(field) == doc[field] else d for d in self.all(name)]
            self._write(name, docs)

    def create(self, name, doc):
        with _lock:
            if self.get(name, doc[COLLECTIONS[name][1]]) is None:
                self.add(name, doc)

    def claim(self, name, key, flag):
        with _lock:
            doc = self.get(name, key)
            if doc is None or doc.get(flag):
                return False
            self.update(name, {**doc, flag: True})
            return True

    def change_if(self, name, key, expected, changes, remove):
        with _lock:
            doc = self.get(name, key)
            if doc is None or any(doc.get(k) != v for k, v in expected.items()):
                return False
            self.update(name, {k: v for k, v in {**doc, **changes}.items() if k not in remove})
            return True

    def release(self, name, key, flag):
        with _lock:
            doc = self.get(name, key)
            if doc and doc.pop(flag, None):
                self.update(name, doc)

    def delete(self, name, key):
        with _lock:
            self._write(name, [d for d in self.all(name) if d.get(COLLECTIONS[name][1]) != key])

    def find_customer_by_job(self, job_id):
        return next((c for c in self.all("customers")
                     if any(j.get("job_id") == job_id for j in c.get("jobs", []))), None)

    def find_customers_by_phone(self, phone):
        return [c for c in self.all("customers") if (c.get("contact") or {}).get("phone") == phone and c["contact"].get("verified") is True]

    def ping(self):
        pass


class _MongoBackend:
    """Each document keeps its key in _id, its insertion order in _seq, and its worker in _w (none for Ravi)."""

    def __init__(self, uri):
        from pymongo import MongoClient
        self.db = MongoClient(uri, serverSelectionTimeoutMS=TIMEOUT_MS, connectTimeoutMS=TIMEOUT_MS)[DB_NAME]
        with acting_for(RAVI):  # the files in the repo are his
            self._copy_json_files_once()

    def _copy_json_files_once(self):
        if self.db["meta"].find_one({"_id": "json_import"}):
            return
        files = _JsonBackend()
        for name, (_, field) in COLLECTIONS.items():
            for i, doc in enumerate(files.all(name)):
                if field in doc:
                    body = {k: v for k, v in doc.items() if k != "_id"}
                    # $setOnInsert: never overwrite something already in the database
                    self.db[name].update_one({"_id": doc[field]}, {"$setOnInsert": {**body, "_seq": i}}, upsert=True)
        self.db["meta"].update_one({"_id": "json_import"}, {"$set": {"done": True}}, upsert=True)

    @staticmethod
    def _mine(name):
        """The part of every query that leaves out other workers."""
        if name in GLOBAL:
            return {}
        return {"_w": {"$exists": False}} if scope() == RAVI else {"_w": scope()}

    @classmethod
    def _one(cls, name, key):
        return {"_id": key if name in GLOBAL or scope() == RAVI else f"{scope()}/{key}", **cls._mine(name)}

    @staticmethod
    def _clean(name, doc):
        if doc is None:
            return None
        doc.pop("_seq", None)
        worker_id = doc.pop("_w", None)
        if name != "customers":
            doc.pop("_id", None)
        elif worker_id:
            doc["_id"] = doc["_id"].removeprefix(f"{worker_id}/")
        return doc

    def all(self, name):
        return [self._clean(name, d) for d in self.db[name].find(self._mine(name)).sort("_seq", 1)]

    def get(self, name, key):
        return self._clean(name, self.db[name].find_one(self._one(name, key)))

    def add(self, name, doc):
        one = self._one(name, doc[COLLECTIONS[name][1]])
        mark = {} if name in GLOBAL or scope() == RAVI else {"_w": scope()}
        self.db[name].replace_one(one, {**doc, "_id": one["_id"], "_seq": time.time_ns(), **mark}, upsert=True)

    def update(self, name, doc):
        key = doc[COLLECTIONS[name][1]]
        body = {k: v for k, v in doc.items() if k != "_id"}
        self.db[name].update_one(self._one(name, key), {"$set": body})

    def create(self, name, doc):
        key = doc[COLLECTIONS[name][1]]
        body = {k: v for k, v in doc.items() if k != "_id"}
        self.db[name].update_one(self._one(name, key), {"$setOnInsert": {**body, "_seq": time.time_ns()}}, upsert=True)

    def claim(self, name, key, flag):
        # One atomic step, so two servers can never both claim the same flag
        return self.db[name].update_one({**self._one(name, key), flag: {"$ne": True}}, {"$set": {flag: True}}).modified_count == 1

    def change_if(self, name, key, expected, changes, remove):
        # None in the filter also matches a missing field
        step = {}
        if changes:
            step["$set"] = changes
        if remove:
            step["$unset"] = {f: "" for f in remove}
        return self.db[name].update_one({**expected, **self._one(name, key)}, step).matched_count == 1

    def release(self, name, key, flag):
        self.db[name].update_one(self._one(name, key), {"$unset": {flag: ""}})

    def delete(self, name, key):
        self.db[name].delete_one(self._one(name, key))

    def snapshot(self):
        return {name: list(self.db[name].find()) for name in [*COLLECTIONS, "meta"] if name not in ("join_forms", "system")}

    def find_customer_by_job(self, job_id):
        return self._clean("customers", self.db["customers"].find_one({"jobs.job_id": job_id, **self._mine("customers")}))

    def find_customers_by_phone(self, phone):
        return [self._clean("customers", d) for d in self.db["customers"].find({"contact.phone": phone, "contact.verified": True, **self._mine("customers")})]

    def ping(self):
        self.db.command("ping")


_mongo = None


def _backend():
    """Connects on first use, so a database outage never stops the server from starting."""
    global _mongo
    if not config.MONGODB_URI:
        return _JsonBackend()
    with _lock:
        if _mongo is None:
            _mongo = _MongoBackend(config.MONGODB_URI)
        return _mongo


def all_docs(name: str) -> list[dict]:
    """Every document in a collection, oldest first."""
    return _backend().all(name)


def get(name: str, key: str) -> dict | None:
    return _backend().get(name, key)


def add(name: str, doc: dict) -> None:
    """Save a document as the newest one, replacing any document with the same key."""
    _backend().add(name, doc)


def update(name: str, doc: dict) -> None:
    """Save changes to an existing document, keeping its place in the order."""
    _backend().update(name, doc)


def create(name: str, doc: dict) -> None:
    """Save a document only if there is none with the same key yet."""
    _backend().create(name, doc)


def claim(name: str, key: str, flag: str) -> bool:
    """Set a flag on a document. True only for the one caller that set it first."""
    return _backend().claim(name, key, flag)


def change_if(name: str, key: str, expected: dict, changes: dict, remove: list[str] = ()) -> bool:
    """Change a document in one atomic step, only if its fields still have the expected values (None: not set).
    True only when it was really changed."""
    return _backend().change_if(name, key, expected, changes, remove)


def release(name: str, key: str, flag: str) -> None:
    """Remove a flag set by claim(), so it can be claimed again."""
    _backend().release(name, key, flag)


def delete(name: str, key: str) -> None:
    _backend().delete(name, key)


def find_customer_by_job(job_id: str) -> dict | None:
    return _backend().find_customer_by_job(job_id)


def find_customers_by_phone(phone: str) -> list[dict]:
    """The current worker's customers whose number is proven, see same_person.py. A number that was only typed is never found."""
    on_whatsapp = get("customers", f"whatsapp:{phone}")
    return _backend().find_customers_by_phone(phone) + ([on_whatsapp] if on_whatsapp else [])


def snapshot() -> dict[str, list[dict]] | None:
    """Every document of every worker exactly as MongoDB has it, for backup.py. None for the JSON files."""
    return _backend().snapshot() if config.MONGODB_URI else None


def status() -> dict:
    """Which storage is in use and whether it answers. Never includes the connection string."""
    kind = "mongodb" if config.MONGODB_URI else "local files"
    try:
        _backend().ping()
        return {"storage": kind, "connected": True}
    except Exception as e:
        return {"storage": kind, "connected": False, "error": type(e).__name__}
