from __future__ import annotations

import asyncio
import os
import random
import time
from dataclasses import dataclass

from utils.logger import get_logger


logger = get_logger("network.proxy_pool")


@dataclass
class ProxyState:
    proxy: str
    failures: int = 0
    successes: int = 0
    cooldown_until: float = 0.0


class ProxyPool:
    def __init__(
        self,
        proxies: list[str],
        *,
        max_failures: int = 3,
        cooldown_seconds: float = 180.0,
    ) -> None:
        self._states = {proxy: ProxyState(proxy) for proxy in proxies}
        self._max_failures = max_failures
        self._cooldown_seconds = cooldown_seconds
        self._lock = asyncio.Lock()

    @classmethod
    def from_env(cls) -> "ProxyPool | None":
        proxies: list[str] = []
        list_value = os.getenv("PROXY_LIST", "").strip()
        if list_value:
            proxies.extend([p.strip() for p in list_value.split(",") if p.strip()])
        file_path = os.getenv("PROXY_FILE", "").strip()
        if file_path and os.path.exists(file_path):
            with open(file_path, "r", encoding="utf-8") as handle:
                for line in handle:
                    proxy = line.strip()
                    if proxy:
                        proxies.append(proxy)
        if not proxies:
            return None
        return cls(proxies)

    async def get_proxy(self) -> str | None:
        async with self._lock:
            available = [
                state for state in self._states.values()
                if time.monotonic() >= state.cooldown_until
            ]
            if not available:
                return None
            state = random.choice(available)
            return state.proxy

    async def report_success(self, proxy: str | None) -> None:
        if not proxy:
            return
        async with self._lock:
            state = self._states.get(proxy)
            if not state:
                return
            state.successes += 1
            if state.failures > 0:
                state.failures -= 1

    async def report_failure(self, proxy: str | None) -> None:
        if not proxy:
            return
        async with self._lock:
            state = self._states.get(proxy)
            if not state:
                return
            state.failures += 1
            if state.failures >= self._max_failures:
                state.cooldown_until = time.monotonic() + self._cooldown_seconds
                state.failures = 0
                logger.info("Proxy cooldown: %s", proxy)

    async def size(self) -> int:
        async with self._lock:
            return len(self._states)

    async def health_check(self, test_url: str = "https://example.com", timeout_seconds: float = 8.0) -> None:
        try:
            import aiohttp
        except Exception:
            logger.warning("aiohttp is required for proxy health checks")
            return

        async with aiohttp.ClientSession() as session:
            proxies = list(self._states.keys())
            for proxy in proxies:
                try:
                    async with session.get(test_url, proxy=proxy, timeout=timeout_seconds) as resp:
                        if resp.status < 400:
                            await self.report_success(proxy)
                        else:
                            await self.report_failure(proxy)
                except Exception:
                    await self.report_failure(proxy)
