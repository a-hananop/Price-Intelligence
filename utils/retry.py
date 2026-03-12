from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass
from typing import Awaitable, Callable, TypeVar

from utils.logger import get_logger


logger = get_logger("utils.retry")
T = TypeVar("T")


class RetryableError(Exception):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class RetryConfig:
    max_attempts: int = 3
    backoff_base: float = 0.6
    backoff_max: float = 8.0
    jitter: float = 0.4


def _backoff_delay(attempt: int, base: float, cap: float, jitter: float) -> float:
    exp = base * (2 ** max(0, attempt - 1))
    delay = min(cap, exp)
    if jitter > 0:
        delay += random.uniform(0.0, jitter)
    return min(delay, cap)


async def async_retry(
    fn: Callable[[], Awaitable[T]],
    config: RetryConfig,
    *,
    label: str = "",
    retry_exceptions: tuple[type[BaseException], ...] = (Exception,),
    on_retry: Callable[[BaseException, int], None] | None = None,
) -> T:
    last_exc: BaseException | None = None
    attempts = max(1, config.max_attempts)
    for attempt in range(1, attempts + 1):
        try:
            return await fn()
        except retry_exceptions as exc:  # type: ignore[misc]
            last_exc = exc
            if attempt >= attempts:
                break
            delay = _backoff_delay(attempt, config.backoff_base, config.backoff_max, config.jitter)
            if on_retry:
                on_retry(exc, attempt)
            await asyncio.sleep(delay)
    if last_exc:
        tag = f"{label} " if label else ""
        logger.warning("%sretry failed after %s attempts: %s", tag, attempts, last_exc)
    raise last_exc or RuntimeError("Retry failed without exception")
