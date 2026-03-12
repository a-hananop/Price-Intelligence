from __future__ import annotations

import asyncio
import os
import random
import time
from dataclasses import dataclass

import aiohttp

from utils.logger import get_logger


logger = get_logger("network.proxy_pool")
REQUEST_SEMAPHORE = asyncio.Semaphore(20)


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
        self._session: aiohttp.ClientSession | None = None
        self._session_cm: aiohttp.ClientSession | None = None
        self._session_lock = asyncio.Lock()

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

    async def start(self) -> None:
        if self._session:
            return
        async with self._session_lock:
            if self._session:
                return
            timeout = aiohttp.ClientTimeout(total=30)
            connector = aiohttp.TCPConnector(ssl=False)
            self._session_cm = aiohttp.ClientSession(timeout=timeout, connector=connector)
            self._session = await self._session_cm.__aenter__()

    async def close(self) -> None:
        if self._session_cm:
            await self._session_cm.__aexit__(None, None, None)
            self._session_cm = None
            self._session = None
        elif self._session:
            await self._session.close()
            self._session = None

    async def health_check(
        self,
        test_url: str = "https://example.com",
        timeout_seconds: float = 8.0,
        max_retries: int = 3,
    ) -> None:
        await self.start()
        if not self._session:
            logger.warning("Proxy health check skipped: session unavailable")
            return

        proxies = list(self._states.keys())
        for proxy in proxies:
            for attempt in range(max_retries):
                try:
                    async with REQUEST_SEMAPHORE:
                        async with self._session.get(test_url, proxy=proxy, timeout=timeout_seconds) as resp:
                            if resp.status < 400:
                                await self.report_success(proxy)
                            else:
                                await self.report_failure(proxy)
                            break
                except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionResetError):
                    if attempt >= max_retries - 1:
                        await self.report_failure(proxy)
                        break
                    await asyncio.sleep(2 ** attempt)
