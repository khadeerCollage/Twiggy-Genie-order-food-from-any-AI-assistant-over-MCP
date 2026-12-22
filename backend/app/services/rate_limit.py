"""A small in-memory rate limiter.

Memory is enough because we run one process. With several, the counts would
have to move to a shared store such as Redis.
"""

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request


class RateLimit:
    def __init__(self, limit: int, seconds: int, message: str = "Too many requests. Please wait a minute."):
        self.message = message
        self.limit = limit
        self.seconds = seconds
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        # Forget everyone who has been quiet, so the dictionary can't grow forever.
        if len(self.hits) > 1000:
            for old in [k for k, times in self.hits.items() if now - times[-1] > self.seconds]:
                del self.hits[old]
        times = self.hits[key]
        while times and now - times[0] > self.seconds:
            times.popleft()
        if len(times) >= self.limit:
            raise HTTPException(429, self.message, {"Retry-After": str(self.seconds)})
        times.append(now)


def client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"
