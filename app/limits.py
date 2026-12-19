"""How many requests each API key may make (design note D5).

Counted in this process's memory, so it costs no database write per request. The price: the counts
start again when the server restarts, and each copy of the server would count on its own.
"""

import math
import time
from collections.abc import Callable
from threading import Lock

REQUESTS_PER_MINUTE = 60


class RateLimit:
    """So many requests per key in each window of time. A key's window opens with its first request,
    and when it ends the count starts again. So a key can use the end of one window and the start of
    the next together: at most twice the limit in a short moment, which is fine here."""

    def __init__(
        self, limit: int, seconds: float = 60, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.limit = limit
        self.seconds = seconds
        self.clock = clock
        # Key number -> when its window opened, and the requests it has used. Only valid keys get
        # here, so it can't grow beyond the list of keys.
        self.windows: dict[int, tuple[float, int]] = {}
        self.lock = Lock()  # requests run in several threads, and may arrive at the same moment

    def wait(self, key_id: int) -> int:
        """Count one request. 0 means go ahead; otherwise, the seconds until the next one may."""
        with self.lock:
            now = self.clock()
            opened, used = self.windows.get(key_id, (now, 0))
            if now - opened >= self.seconds:
                opened, used = now, 0
            if used >= self.limit:
                return math.ceil(opened + self.seconds - now)
            self.windows[key_id] = (opened, used + 1)
            return 0


rate_limit = RateLimit(REQUESTS_PER_MINUTE)
