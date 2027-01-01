"""Limits that protect the Gemini quota, which Telegram and the website share.

Kept in memory: a restart starts counting again. The limit per customer and day is counted from the saved chat, see web.py.
"""
import threading
import time
from collections import defaultdict, deque

WEB_REQUESTS = 10  # of the 15 a minute of the free Gemini plan
WEB_PER_DAY = 300
WAIT = 20  # seconds a website customer waits for a free request
_TURN = 3  # requests a normal message needs


class Window:
    """At most `limit` in `seconds` for each key."""

    def __init__(self, limit: int, seconds: float):
        self.limit, self.seconds = limit, seconds
        self._times = defaultdict(deque)
        self._lock = threading.Lock()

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


class ModelBudget:
    """Every Gemini request is counted here. Telegram is never stopped. The website starts one only while fewer than
    WEB_REQUESTS were made in the last minute by both together, so it gives way when Telegram is busy."""

    def __init__(self, clock=time.monotonic, sleep=time.sleep):
        self._clock, self._sleep = clock, sleep
        self._times, self._web_today = deque(), deque()
        self._lock = threading.Lock()

    def telegram(self) -> None:
        with self._lock:
            self._times.append(self._clock())

    def _try_web(self, room: int) -> bool:
        with self._lock:
            now = self._clock()
            while self._times and self._times[0] <= now - 60:
                self._times.popleft()
            while self._web_today and self._web_today[0] <= now - 86400:
                self._web_today.popleft()
            if len(self._times) + room > WEB_REQUESTS or len(self._web_today) >= WEB_PER_DAY:
                return False
            self._times.append(now)
            self._web_today.append(now)
            return True

    def web(self, first: bool) -> bool:
        """first: of this message. It starts only when there is room for the whole answer, so few stop half way."""
        end = self._clock() + WAIT
        while not self._try_web(_TURN if first else 1):
            if self._clock() >= end:
                return False
            self._sleep(0.5)
        return True


model = ModelBudget()
