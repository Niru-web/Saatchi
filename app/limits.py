"""Limits that protect the Gemini quota, which Telegram and the website share, and all workers.

Kept in memory: a restart starts counting again. The limit per customer and day is counted from the saved chat, see web.py.
"""
import threading
import time
from collections import Counter, defaultdict, deque

from . import storage, workers

PER_MINUTE = 15  # the free Gemini plan
WEB_REQUESTS = 10  # of them
WEB_PER_DAY = 300
WAIT = 20  # seconds a website customer waits for a free request
_TURN = 3  # requests a normal message needs


class Window:
    """At most `limit` in `seconds` for each key."""

    def __init__(self, limit: int, seconds: float):
        self.limit, self.seconds = limit, seconds
        self._times = defaultdict(deque)
        self._lock = threading.Lock()

    def free(self, key: str = "") -> bool:
        """Would take() say yes? Counts nothing."""
        now = time.monotonic()
        with self._lock:
            return sum(t > now - self.seconds for t in self._times.get(key, ())) < self.limit

    def take(self, key: str = "") -> bool:
        now = time.monotonic()
        with self._lock:
            if len(self._times) > 5000:  # forget everybody who is quiet
                for k in [k for k, t in self._times.items() if t[-1] <= now - self.seconds]:
                    del self._times[k]
            times = self._times[key]
            while times and times[0] <= now - self.seconds:
                times.popleft()
            if len(times) >= self.limit:
                return False
            times.append(now)
            return True


def _worker() -> str:
    """Whose customer is served, '' for a sign-up."""
    try:
        return workers.current_id()
    except storage.NoWorker:
        return ""


def _everybody() -> list[str]:
    try:
        return workers.active_ids()
    except Exception as e:
        print("Workers not read, the limit is not shared:", type(e).__name__)
        return []


class ModelBudget:
    """Every Gemini request is counted here, with the worker it was for. The website starts one only while fewer than
    WEB_REQUESTS were made in the last minute by both together, so it gives way when Telegram is busy.

    One busy worker must not leave the others without answers:
    - Telegram: near the limit of a minute, a worker above their share gives way, and the message goes to that worker
      instead. The only worker of Saatchi is never stopped.
    - Website, minute: of those who wait, the worker with the fewest requests goes first.
    - Website, day: half is divided equally and kept for each worker. The other half is for whoever needs it."""

    def __init__(self, clock=time.monotonic, sleep=time.sleep):
        self._clock, self._sleep = clock, sleep
        self._times, self._web_today = deque(), deque()  # (time, worker)
        self._waiting = Counter()
        self._lock = threading.Lock()

    def _forget(self, now: float) -> None:
        while self._times and self._times[0][0] <= now - 60:
            self._times.popleft()
        while self._web_today and self._web_today[0][0] <= now - 86400:
            self._web_today.popleft()

    def telegram(self, first: bool = False) -> bool:
        """first: of a customer's message. Only that one can be refused: a started answer is finished."""
        me, everybody = _worker(), _everybody() if first else []
        with self._lock:
            now = self._clock()
            self._forget(now)
            if first and set(everybody) - {me}:
                used = Counter(w for _, w in self._times)
                busy = len({*used, me} - {""})
                # Alone in this minute, a worker still leaves room for one answer to somebody else
                share = PER_MINUTE // busy if busy > 1 else PER_MINUTE - _TURN
                if len(self._times) + _TURN > PER_MINUTE and used[me] + _TURN > share:
                    return False
            self._times.append((now, me))
            return True

    def _day_left(self, me: str, everybody: list[str]) -> bool:
        used = Counter(w for _, w in self._web_today)
        kept = WEB_PER_DAY // 2 // max(len(everybody), 1)
        for_others = sum(max(0, kept - used[w]) for w in everybody if w != me)
        return len(self._web_today) < WEB_PER_DAY and (
            used[me] < kept or len(self._web_today) + for_others < WEB_PER_DAY)

    def _try_web(self, room: int, me: str, everybody: list[str]) -> bool:
        with self._lock:
            now = self._clock()
            self._forget(now)
            if len(self._times) + room > WEB_REQUESTS or not self._day_left(me, everybody):
                return False
            if room > 1:
                used = Counter(w for _, w in self._times)
                # Somebody who has no day's limit left does not hold up the others
                if any(used[w] < used[me] and self._day_left(w, everybody) for w in self._waiting if w != me):
                    return False
            self._times.append((now, me))
            self._web_today.append((now, me))
            return True

    def web(self, first: bool) -> bool:
        """first: of this message. It starts only when there is room for the whole answer, so few stop half way."""
        me, everybody = _worker(), _everybody()
        end = self._clock() + WAIT
        with self._lock:
            self._waiting[me] += first
        try:
            while not self._try_web(_TURN if first else 1, me, everybody):
                if self._clock() >= end:
                    return False
                self._sleep(0.5)
            return True
        finally:
            with self._lock:
                self._waiting[me] -= first
                self._waiting += Counter()  # without those at 0


model = ModelBudget()
