from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Iterable
from urllib.parse import parse_qs, urlencode, urlparse

import aiohttp
from bs4 import BeautifulSoup

from discovery.domain_validator import REQUEST_SEMAPHORE, DomainValidator, is_blocked_domain, normalize_domain
from network.http_client import AsyncHttpClient
from pipeline.storage import StorageBackend
from utils.logger import get_logger


logger = get_logger("discovery.pk_store_discovery")


@dataclass
class DiscoveryConfig:
    search_queries: list[str] = field(default_factory=lambda: [
        "buy online pakistan",
        "electronics store pakistan",
        "shop online pakistan",
        "fashion store pakistan",
        "inurl pakistan",
    ])
    directory_urls: list[str] = field(default_factory=lambda: [
        "https://www.daraz.pk/",
        "https://www.priceoye.pk/",
        "https://www.telemart.pk/",
    ])
    max_results_per_query: int = 30
    validate_concurrency: int = 25
    expansion_depth: int = 2
    max_candidates: int = 5000
    sitemap_expansion_limit: int = 200
    product_page_samples: int = 5
    expansion_concurrency: int = 10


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
        async with REQUEST_SEMAPHORE:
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
        async with REQUEST_SEMAPHORE:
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

        candidates.update(await self._google_discover())

        if self.provider:
            for query in self.config.search_queries:
                try:
                    links = await self.provider.search(query, self.config.max_results_per_query)
                    candidates.update(_domains_from_urls(links))
                except Exception as exc:
                    logger.warning("Search failed for %s: %s", query, exc)

        for url in self.config.directory_urls:
            try:
                async with REQUEST_SEMAPHORE:
                    result = await self.client.fetch(url, allow_statuses=(403, 401))
                candidates.update(_domains_from_html(result.text))
            except Exception as exc:
                logger.debug("Directory crawl failed for %s: %s", url, exc)

        normalized = {normalize_domain(domain) for domain in candidates if domain}
        normalized = {d for d in normalized if d and not is_blocked_domain(d)}

        if not normalized:
            return []

        seen: set[str] = set()
        valid_domains: set[str] = set()
        to_validate = sorted(normalized)
        depth = 0

        while to_validate and depth <= self.config.expansion_depth:
            batch = [d for d in to_validate if d and d not in seen]
            if not batch:
                break
            for domain in batch:
                seen.add(domain)

            semaphore = asyncio.Semaphore(self.config.validate_concurrency)

            async def _validate(domain: str) -> str | None:
                async with semaphore:
                    try:
                        if is_blocked_domain(domain):
                            return None
                        result = await self.validator.validate(domain)
                        if result.is_valid and not is_blocked_domain(result.domain):
                            if self.storage:
                                await self.storage.save_domain({
                                    "domain": result.domain,
                                    "source": "discovery",
                                    "signals": result.signals,
                                })
                            return result.domain
                    except Exception as exc:
                        logger.warning("Domain validation failed for %s: %s", domain, exc)
                    return None

            results = await asyncio.gather(*[_validate(domain) for domain in batch], return_exceptions=True)
            newly_valid = {r for r in results if isinstance(r, str)}
            valid_domains.update(newly_valid)

            if depth >= self.config.expansion_depth or len(seen) >= self.config.max_candidates:
                break

            expansion = await self._expand_domains(newly_valid)
            expansion = {d for d in expansion if d and d not in seen}
            to_validate = sorted(expansion)
            depth += 1

        return sorted(valid_domains)

    async def _google_discover(self) -> set[str]:
        client = _GoogleSearchClient(max_results=self.config.max_results_per_query)
        links = await client.search(self.config.search_queries)
        return _domains_from_urls(links)

    async def _expand_domains(self, domains: Iterable[str]) -> set[str]:
        if not domains:
            return set()
        semaphore = asyncio.Semaphore(self.config.expansion_concurrency)

        async def _expand(domain: str) -> set[str]:
            async with semaphore:
                return await self._discover_from_sitemaps(domain)

        results = await asyncio.gather(*[_expand(d) for d in domains], return_exceptions=True)
        expanded: set[str] = set()
        for result in results:
            if isinstance(result, set):
                expanded.update(result)
        return expanded

    async def _discover_from_sitemaps(self, domain: str) -> set[str]:
        sitemap_roots = [
            f"https://{domain}/sitemap.xml",
            f"https://{domain}/sitemap_index.xml",
            f"http://{domain}/sitemap.xml",
            f"http://{domain}/sitemap_index.xml",
        ]
        urls: list[str] = []
        visited: set[str] = set()
        queue = list(sitemap_roots)
        while queue and len(urls) < self.config.sitemap_expansion_limit:
            sitemap_url = queue.pop(0)
            if sitemap_url in visited:
                continue
            visited.add(sitemap_url)
            xml_text = await self._fetch_sitemap_text(sitemap_url)
            if not xml_text:
                continue
            for loc in _parse_sitemap_urls(xml_text):
                if _is_xml_url(loc):
                    if loc not in visited:
                        queue.append(loc)
                else:
                    urls.append(loc)
                if len(urls) >= self.config.sitemap_expansion_limit:
                    break

        expanded_domains = _external_domains(domain, urls)

        product_urls = [u for u in urls if _is_product_url(u)]
        if not product_urls and urls:
            product_urls = urls[: self.config.product_page_samples]
        for product_url in product_urls[: self.config.product_page_samples]:
            html = await self._fetch_client_text(product_url)
            if not html:
                continue
            for found in _domains_from_html(html):
                normalized = normalize_domain(found)
                if normalized and normalized != domain and not is_blocked_domain(normalized):
                    expanded_domains.add(normalized)

        expanded_domains = {d for d in expanded_domains if d and not is_blocked_domain(d)}
        return expanded_domains

    async def _fetch_client_text(self, url: str) -> str:
        for attempt in range(3):
            try:
                async with REQUEST_SEMAPHORE:
                    result = await self.client.fetch(url, allow_statuses=(401, 403, 404))
                return result.text or ""
            except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionResetError, Exception):
                if attempt >= 2:
                    return ""
                await _sleep_backoff(attempt)
        return ""

    async def _fetch_sitemap_text(self, url: str) -> str:
        if url.lower().endswith(".xml.gz"):
            return ""
        try:
            async with REQUEST_SEMAPHORE:
                result = await self.client.fetch(url, allow_statuses=(401, 403, 404), retry=False)
            if not result.text:
                return ""
            if len(result.text) > 1_000_000:
                return ""
            return result.text
        except Exception:
            return ""


def _domains_from_urls(urls: Iterable[str]) -> set[str]:
    domains = set()
    for url in urls:
        parsed = urlparse(url)
        if parsed.netloc:
            domains.add(parsed.netloc)
    return domains


def _domains_from_html(html: str) -> set[str]:
    if not html:
        return set()
    soup = BeautifulSoup(html or "", "lxml")
    urls = []
    for a in soup.select("a[href]"):
        href = a.get("href") or ""
        if href.startswith("http"):
            urls.append(href)
    return _domains_from_urls(urls)


def _extract_google_links(html: str) -> list[str]:
    if not html:
        return []
    soup = BeautifulSoup(html or "", "lxml")
    links: list[str] = []
    for a in soup.select("a[href]"):
        href = a.get("href") or ""
        if href.startswith("/url?"):
            parsed = urlparse(href)
            qs = parse_qs(parsed.query)
            target = qs.get("q", [""])[0]
            if target.startswith("http"):
                links.append(target)
        elif href.startswith("http"):
            links.append(href)
    return links


def _is_xml_url(url: str) -> bool:
    lowered = url.lower()
    return lowered.endswith(".xml") and not lowered.endswith(".xml.gz")


def _parse_sitemap_urls(xml_text: str) -> list[str]:
    if not xml_text:
        return []
    if len(xml_text) > 1_000_000:
        return []
    soup = BeautifulSoup(xml_text or "", "xml")
    urls = []
    for loc in soup.find_all("loc"):
        if loc.text:
            loc_text = loc.text.strip()
            if loc_text.lower().endswith(".xml.gz"):
                continue
            urls.append(loc_text)
    return urls


def _is_product_url(url: str) -> bool:
    if not url:
        return False
    path = urlparse(url).path.lower()
    return any(token in path for token in ("/product", "/products", "/p/", "/item", "/buy", "/shop"))


def _external_domains(base_domain: str, urls: Iterable[str]) -> set[str]:
    domains = set()
    for url in urls:
        parsed = urlparse(url)
        if parsed.netloc:
            domain = normalize_domain(parsed.netloc)
            if domain and domain != base_domain:
                domains.add(domain)
    return domains


async def _sleep_backoff(attempt: int) -> None:
    await asyncio.sleep(2 ** attempt)


class _GoogleSearchClient:
    def __init__(self, *, max_results: int) -> None:
        self.max_results = max_results

    async def search(self, queries: list[str]) -> set[str]:
        links: set[str] = set()
        timeout = aiohttp.ClientTimeout(total=30, connect=10, sock_read=20)
        connector = aiohttp.TCPConnector(ssl=False)
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        }
        async with aiohttp.ClientSession(timeout=timeout, headers=headers, connector=connector) as session:
            tasks = [self._search_query(session, q) for q in queries]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for result in results:
                if isinstance(result, list):
                    links.update(result)
        return links

    async def _search_query(self, session: aiohttp.ClientSession, query: str) -> list[str]:
        params = {"q": query, "num": str(self.max_results)}
        url = f"https://www.google.com/search?{urlencode(params)}"
        for attempt in range(3):
            try:
                async with REQUEST_SEMAPHORE:
                    async with session.get(url) as resp:
                        if resp.status >= 400:
                            raise aiohttp.ClientError(f"status={resp.status}")
                        html = await resp.text()
                return _extract_google_links(html)
            except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionResetError):
                if attempt >= 2:
                    return []
                await _sleep_backoff(attempt)
        return []


    async def _fetch_url(self, session: aiohttp.ClientSession, url: str) -> str:
        for attempt in range(3):
            try:
                async with REQUEST_SEMAPHORE:
                    async with session.get(url) as resp:
                        if resp.status >= 400:
                            raise aiohttp.ClientError(f"status={resp.status}")
                        return await resp.text()
            except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionResetError):
                if attempt >= 2:
                    return ""
                await _sleep_backoff(attempt)
        return ""
