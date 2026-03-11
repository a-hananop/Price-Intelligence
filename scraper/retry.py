from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Callable, Iterable

import requests

from utils.logger import get_logger


logger = get_logger("scraper.retry")


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    backoff_base: float = 0.6
    backoff_max: float = 6.0
    retry_statuses: tuple[int, ...] = (429, 500, 502, 503, 504)


def _backoff_delay(attempt: int, base: float, cap: float) -> float:
    exp = base * (2 ** max(0, attempt - 1))
    jitter = random.uniform(0.0, base)
    return min(cap, exp + jitter)


def retry_request(
    request_fn: Callable[[], requests.Response],
    policy: RetryPolicy,
    label: str | None = None,
) -> requests.Response:
    """
    Execute request_fn with retries on HTTP errors, 429/5xx, and timeouts.
    """
    last_exc: Exception | None = None
    for attempt in range(1, max(1, policy.max_attempts) + 1):
        try:
            response = request_fn()
            if response.status_code in policy.retry_statuses:
                raise requests.HTTPError(f"HTTP {response.status_code}", response=response)
            return response
        except (requests.Timeout, requests.ConnectionError, requests.HTTPError) as exc:
            last_exc = exc
            if attempt >= policy.max_attempts:
                break
            delay = _backoff_delay(attempt, policy.backoff_base, policy.backoff_max)
            tag = f"{label} " if label else ""
            logger.warning("%sretry %s/%s after error: %s", tag, attempt, policy.max_attempts, exc)
            time.sleep(delay)

    raise last_exc or requests.RequestException("Request failed after retries")

