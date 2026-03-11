from __future__ import annotations

import random
import time


def random_delay(min_seconds: float = 2.0, max_seconds: float = 5.0) -> None:
    if min_seconds <= 0 and max_seconds <= 0:
        return
    low = max(0.0, min_seconds)
    high = max(low, max_seconds)
    time.sleep(random.uniform(low, high))

