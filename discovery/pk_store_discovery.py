from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Iterable
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from discovery.domain_validator import DomainValidator, normalize_domain
from network.http_client import AsyncHttpClient
from pipeline.storage import StorageBackend
from utils.logger import get_logger


logger = get_logger("discovery.pk_store_discovery")


@dataclass
class DiscoveryConfig:
    search_queries: list[str] = field(default_factory=lambda: [
        "site:.pk \"add to cart\"",
        "site:.pk \"buy now\"",
        "site:.pk \"online store\"",
        "site:.pk \"Rs.\"",
    ])
    directory_urls: list[str] = field(default_factory=lambda: [
        "https://www.daraz.pk/",
        "https://www.priceoye.pk/",
        "https://www.telemart.pk/",
    ])
    max_results_per_query: int = 30
    validate_concurrency: int = 25


class SearchProvider:
    async def search(self, query: str, limit: int) -> list[str]:
        raise NotImplementedError


class SearxNGProvider(SearchProvider):
    def __init__(self, client: AsyncHttpClient, base_url: str) -> None:
        self.client = client
        self.base_url = base_url.rstrip("/")

    async def search(self, query: str, limit: int) -> list[str]:
        from urllib.parse import quote_plus

        url = f"{self.base_url}/search?q={quote_plus(query)}&format=json&language=en"
        result = await self.client.fetch(url, headers={"Accept": "application/json"})
        data = json.loads(result.text or "{}")
        links = []
        for item in data.get("results", []):
            link = item.get("url")
            if link:
                links.append(link)
            if len(links) >= limit:
                break
        return links


class SerperProvider(SearchProvider):
    def __init__(self, client: AsyncHttpClient, api_key: str, endpoint: str = "https://google.serper.dev/search") -> None:
        self.client = client
        self.api_key = api_key
        self.endpoint = endpoint

    async def search(self, query: str, limit: int) -> list[str]:
        payload = {"q": query, "num": limit}
        headers = {
            "X-API-KEY": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        result = await self.client.fetch(self.endpoint, method="POST", headers=headers, json_payload=payload)
        data = json.loads(result.text or "{}")
        links = []
        for item in data.get("organic", []):
            link = item.get("link")
            if link:
                links.append(link)
            if len(links) >= limit:
                break
        return links


class PkStoreDiscovery:
    def __init__(
        self,
        client: AsyncHttpClient,
        validator: DomainValidator,
        *,
        storage: StorageBackend | None = None,
        provider: SearchProvider | None = None,
        config: DiscoveryConfig | None = None,
    ) -> None:
        self.client = client
        self.validator = validator
        self.storage = storage
        self.config = config or DiscoveryConfig()
        self.provider = provider

    async def discover(self) -> list[str]:
        candidates: set[str] = set()

        if self.provider:
            for query in self.config.search_queries:
                try:
                    links = await self.provider.search(query, self.config.max_results_per_query)
                    candidates.update(_domains_from_urls(links))
                except Exception as exc:
                    logger.warning("Search failed for %s: %s", query, exc)

        for url in self.config.directory_urls:
            try:
                result = await self.client.fetch(url, allow_statuses=(403, 401))
                candidates.update(_domains_from_html(result.text))
            except Exception as exc:
                logger.debug("Directory crawl failed for %s: %s", url, exc)

        normalized = {normalize_domain(domain) for domain in candidates if domain}
        normalized = {d for d in normalized if d}

        if not normalized:
            return []

        semaphore = asyncio.Semaphore(self.config.validate_concurrency)
        valid_domains: list[str] = []

        async def _validate(domain: str) -> None:
            async with semaphore:
                result = await self.validator.validate(domain)
                if result.is_valid:
                    valid_domains.append(result.domain)
                    if self.storage:
                        await self.storage.save_domain({
                            "domain": result.domain,
                            "source": "discovery",
                            "signals": result.signals,
                        })

        await asyncio.gather(*[_validate(domain) for domain in sorted(normalized)])
        return sorted(set(valid_domains))


def _domains_from_urls(urls: Iterable[str]) -> set[str]:
    domains = set()
    for url in urls:
        parsed = urlparse(url)
        if parsed.netloc:
            domains.add(parsed.netloc)
    return domains


def _domains_from_html(html: str) -> set[str]:
    soup = BeautifulSoup(html, "lxml")
    urls = []
    for a in soup.select("a[href]"):
        href = a.get("href") or ""
        if href.startswith("http"):
            urls.append(href)
    return _domains_from_urls(urls)
