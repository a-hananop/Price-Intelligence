from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests
from requests.adapters import HTTPAdapter

from scraper.delay import random_delay
from scraper.retry import RetryPolicy, retry_request
from utils.logger import get_logger
from utils.user_agents import random_user_agent


logger = get_logger("scraper.http")


@dataclass
class HttpClientConfig:
    timeout: tuple[float, float] = (10.0, 25.0)
    rotate_user_agent: bool = True
    min_delay: float = 0.0
    max_delay: float = 0.0
    pool_connections: int = 50
    pool_maxsize: int = 50


class HttpClient:
    def __init__(
        self,
        headers: dict[str, str] | None = None,
        config: HttpClientConfig | None = None,
        retry_policy: RetryPolicy | None = None,
    ) -> None:
        self.config = config or HttpClientConfig()
        self.retry_policy = retry_policy or RetryPolicy()
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                              "AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/120.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            }
        )
        if headers:
            self.session.headers.update(headers)

        adapter = HTTPAdapter(
            pool_connections=self.config.pool_connections,
            pool_maxsize=self.config.pool_maxsize,
        )
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

    def _build_headers(self, extra_headers: dict[str, str] | None) -> dict[str, str]:
        headers = dict(self.session.headers)
        if self.config.rotate_user_agent:
            headers["User-Agent"] = random_user_agent()
        if extra_headers:
            headers.update(extra_headers)
        return headers

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        headers = self._build_headers(kwargs.pop("headers", None))
        timeout = kwargs.pop("timeout", self.config.timeout)

        def do_request() -> requests.Response:
            if self.config.max_delay > 0:
                random_delay(self.config.min_delay, self.config.max_delay)
            return self.session.request(method, url, headers=headers, timeout=timeout, **kwargs)

        return retry_request(do_request, self.retry_policy, label=url)

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        return self.request("GET", url, **kwargs)

    def close(self) -> None:
        try:
            self.session.close()
        except Exception:
            pass

