from __future__ import annotations

import asyncio
import ssl
import time
from dataclasses import dataclass
from typing import Any

import aiohttp
import os

from network.headers import HeadersFactory
from network.proxy_pool import ProxyPool
from utils.logger import get_logger
from utils.retry import RetryConfig, RetryableError, async_retry


logger = get_logger("network.http")
REQUEST_SEMAPHORE = asyncio.Semaphore(20)


@dataclass
class FetchResult:
    url: str
    status: int
    text: str
    headers: dict[str, str]
    proxy: str | None
    elapsed: float
    final_url: str | None = None


class BlockedError(Exception):
    def __init__(self, status: int, url: str) -> None:
        super().__init__(f"Blocked with status {status}")
        self.status = status
        self.url = url


class FetchError(Exception):
    pass


async def _read_limited(resp: aiohttp.ClientResponse, max_bytes: int) -> str:
    chunks: list[bytes] = []
    read = 0
    async for chunk in resp.content.iter_chunked(65536):
        read += len(chunk)
        if read > max_bytes:
            keep = max(0, max_bytes - (read - len(chunk)))
            if keep:
                chunks.append(chunk[:keep])
            break
        chunks.append(chunk)
    data = b"".join(chunks)
    encoding = resp.charset or "utf-8"
    return data.decode(encoding, errors="ignore")


class AsyncHttpClient:
    def __init__(
        self,
        *,
        headers_factory: HeadersFactory | None = None,
        proxy_pool: ProxyPool | None = None,
        timeout_seconds: float = 30.0,
        connect_timeout_seconds: float = 10.0,
        read_timeout_seconds: float = 20.0,
        max_connections: int = 500,
        max_connections_per_host: int = 10,
        max_bytes: int = 2_000_000,
        retry_config: RetryConfig | None = None,
        retry_statuses: tuple[int, ...] = (429, 500, 502, 503, 504),
        blocked_statuses: tuple[int, ...] = (403, 429, 503),
        renderer: Any | None = None,
        use_cloudscraper: bool = False,
    ) -> None:
        self.headers_factory = headers_factory or HeadersFactory()
        self.proxy_pool = proxy_pool
        self.timeout_seconds = timeout_seconds
        self.connect_timeout_seconds = connect_timeout_seconds
        self.read_timeout_seconds = read_timeout_seconds
        self.max_connections = max_connections
        self.max_connections_per_host = max_connections_per_host
        self.max_bytes = max_bytes
        self.retry_config = retry_config or RetryConfig(
            max_attempts=3,
            backoff_base=1.0,
            backoff_max=8.0,
            jitter=0.0,
        )
        self.retry_statuses = retry_statuses
        self.blocked_statuses = blocked_statuses
        self.renderer = renderer
        self.use_cloudscraper = use_cloudscraper
        self._session: aiohttp.ClientSession | None = None
        self._session_cm: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> "AsyncHttpClient":
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

    async def start(self) -> None:
        if self._session:
            return
        timeout = aiohttp.ClientTimeout(
            total=self.timeout_seconds,
            connect=self.connect_timeout_seconds,
            sock_read=self.read_timeout_seconds,
        )
        ssl_verify = os.getenv("CRAWLER_SSL_VERIFY", "false").lower() in ("1", "true", "yes")
        ssl_option = None if ssl_verify else False
        connector = aiohttp.TCPConnector(
            limit=self.max_connections,
            limit_per_host=self.max_connections_per_host,
            ttl_dns_cache=300,
            ssl=ssl_option,
        )
        self._session_cm = aiohttp.ClientSession(timeout=timeout, connector=connector)
        self._session = await self._session_cm.__aenter__()
        if self.proxy_pool and hasattr(self.proxy_pool, "start"):
            await self.proxy_pool.start()

    async def close(self) -> None:
        if self._session_cm:
            await self._session_cm.__aexit__(None, None, None)
            self._session_cm = None
            self._session = None
        elif self._session:
            await self._session.close()
            self._session = None
        if self.renderer and hasattr(self.renderer, "close"):
            await self.renderer.close()
        if self.proxy_pool and hasattr(self.proxy_pool, "close"):
            await self.proxy_pool.close()

    async def fetch(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        allow_statuses: tuple[int, ...] = (),
        render: bool = False,
        data: Any | None = None,
        json_payload: Any | None = None,
        retry: bool = True,
    ) -> FetchResult:
        if render and self.renderer is not None:
            html = await self.renderer.render(url)
            return FetchResult(url=url, status=200, text=html, headers={}, proxy=None, elapsed=0.0)

        if not self._session:
            await self.start()

        async def _do_request() -> FetchResult:
            proxy = await self.proxy_pool.get_proxy() if self.proxy_pool else None
            req_headers = self.headers_factory.build(headers)
            start = time.monotonic()
            try:
                async with REQUEST_SEMAPHORE:
                    async def _request_once(ssl_value: bool | None) -> FetchResult:
                        async with self._session.request(
                            method,
                            url,
                            headers=req_headers,
                            proxy=proxy,
                            data=data,
                            json=json_payload,
                            ssl=ssl_value,
                        ) as resp:
                            text = await _read_limited(resp, self.max_bytes)
                            elapsed = time.monotonic() - start
                            status = resp.status
                            if status in allow_statuses:
                                pass
                            elif status in self.blocked_statuses:
                                raise BlockedError(status, url)
                            if status >= 400 and status not in allow_statuses:
                                if status in self.retry_statuses:
                                    raise RetryableError(f"HTTP {status}", status=status)
                                raise FetchError(f"HTTP {status}")
                            result = FetchResult(
                                url=url,
                                status=status,
                                text=text,
                                headers={k: str(v) for k, v in resp.headers.items()},
                                proxy=proxy,
                                elapsed=elapsed,
                                final_url=str(resp.url),
                            )
                            if self.proxy_pool:
                                await self.proxy_pool.report_success(proxy)
                            return result

                    try:
                        return await _request_once(None)
                    except (aiohttp.ClientConnectorCertificateError, ssl.SSLError):
                        return await _request_once(False)
            except BlockedError as exc:
                if self.proxy_pool:
                    await self.proxy_pool.report_failure(proxy)
                raise RetryableError(str(exc), status=exc.status) from exc
            except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionResetError) as exc:
                if self.proxy_pool:
                    await self.proxy_pool.report_failure(proxy)
                raise exc

        if not retry:
            return await _do_request()

        try:
            return await async_retry(
                _do_request,
                self.retry_config,
                label=url,
                retry_exceptions=(aiohttp.ClientError, asyncio.TimeoutError, ConnectionResetError, RetryableError),
            )
        except Exception:
            if self.use_cloudscraper:
                fallback = await self._fetch_with_cloudscraper(url, headers)
                if fallback:
                    return fallback
            raise

    async def _fetch_with_cloudscraper(
        self,
        url: str,
        headers: dict[str, str] | None,
    ) -> FetchResult | None:
        try:
            import cloudscraper  # type: ignore
        except Exception:
            return None

        async def _do() -> FetchResult:
            scraper = cloudscraper.create_scraper()
            req_headers = self.headers_factory.build(headers)
            start = time.monotonic()
            async with REQUEST_SEMAPHORE:
                resp = await asyncio.to_thread(scraper.get, url, headers=req_headers, timeout=self.timeout_seconds)
            elapsed = time.monotonic() - start
            return FetchResult(
                url=url,
                status=resp.status_code,
                text=resp.text,
                headers={k: str(v) for k, v in resp.headers.items()},
                proxy=None,
                elapsed=elapsed,
                final_url=str(resp.url),
            )

        try:
            return await _do()
        except Exception as exc:
            logger.debug("Cloudscraper failed: %s", exc)
            return None
