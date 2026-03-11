from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field

from utils.logger import get_logger


logger = get_logger("utils.rate_limit")


@dataclass
class DomainState:
    delay: float
    last_request: float = 0.0
    semaphore: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(1))


class _LimitContext:
    def __init__(self, limiter: "DomainRateLimiter", domain: str) -> None:
        self._limiter = limiter
        self._domain = domain

    async def __aenter__(self) -> None:
        await self._limiter._acquire(self._domain)

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self._limiter._release(self._domain)


class DomainRateLimiter:
    def __init__(
        self,
        *,
        min_delay: float = 0.2,
        max_delay: float = 8.0,
        per_domain_concurrency: int = 2,
        penalty: float = 2.0,
        decay: float = 0.9,
        jitter: float = 0.15,
        blocked_statuses: tuple[int, ...] = (403, 429, 503),
    ) -> None:
        self.min_delay = min_delay
        self.max_delay = max_delay
        self.per_domain_concurrency = max(1, per_domain_concurrency)
        self.penalty = penalty
        self.decay = decay
        self.jitter = jitter
        self.blocked_statuses = blocked_statuses
        self._states: dict[str, DomainState] = {}
        self._lock = asyncio.Lock()

    def limit(self, domain: str) -> _LimitContext:
        return _LimitContext(self, domain)

    async def _acquire(self, domain: str) -> None:
        state = await self._get_state(domain)
        await state.semaphore.acquire()
        now = time.monotonic()
        wait_for = (state.last_request + state.delay) - now
        if wait_for > 0:
            await asyncio.sleep(wait_for + random.uniform(0.0, self.jitter))
        state.last_request = time.monotonic()

    def _release(self, domain: str) -> None:
        state = self._states.get(domain)
        if state:
            state.semaphore.release()

    async def _get_state(self, domain: str) -> DomainState:
        async with self._lock:
            state = self._states.get(domain)
            if state is None:
                state = DomainState(
                    delay=self.min_delay,
                    semaphore=asyncio.Semaphore(self.per_domain_concurrency),
                )
                self._states[domain] = state
            return state

    def report(self, domain: str, status: int | None) -> None:
        state = self._states.get(domain)
        if not state:
            return
        if status in self.blocked_statuses:
            state.delay = min(self.max_delay, max(self.min_delay, state.delay) * self.penalty)
            logger.debug("Domain %s throttled: delay=%.2fs", domain, state.delay)
        else:
            if state.delay > self.min_delay:
                state.delay = max(self.min_delay, state.delay * self.decay)
