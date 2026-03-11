from __future__ import annotations

import asyncio
import os

from dotenv import load_dotenv

from crawler.async_engine import AsyncCrawler, CrawlerSettings
from discovery.domain_validator import DomainValidator, normalize_domain
from discovery.pk_store_discovery import DiscoveryConfig, PkStoreDiscovery, SearchProvider, SerperProvider, SearxNGProvider
from network.headers import HeadersFactory
from network.http_client import AsyncHttpClient
from network.proxy_pool import ProxyPool
from pipeline.storage import build_storage
from rendering.playwright_renderer import PlaywrightRenderer
from utils.logger import get_logger


logger = get_logger("run_crawler")


async def main() -> None:
    load_dotenv()

    proxy_pool = ProxyPool.from_env()
    headers_factory = HeadersFactory()

    renderer = None
    if os.getenv("CRAWLER_RENDER_JS", "false").lower() == "true":
        renderer = PlaywrightRenderer()

    client = AsyncHttpClient(
        headers_factory=headers_factory,
        proxy_pool=proxy_pool,
        renderer=renderer,
        use_cloudscraper=os.getenv("USE_CLOUDSCRAPER", "false").lower() == "true",
        max_connections=int(os.getenv("CRAWLER_CONCURRENCY", "500")),
    )

    storage = build_storage()
    await storage.init()

    validator = DomainValidator(client)
    provider = _build_search_provider(client)

    discovery = PkStoreDiscovery(
        client,
        validator,
        storage=storage,
        provider=provider,
        config=_discovery_config_from_env(),
    )

    seed_domains = _seed_domains_from_env()
    if not seed_domains:
        logger.info("Running discovery")
        seed_domains = await discovery.discover()

    crawler = AsyncCrawler(client, storage, settings=CrawlerSettings.from_env(), manage_storage=False)
    await crawler.run(seed_domains)

    await storage.close()


def _build_search_provider(client: AsyncHttpClient) -> SearchProvider | None:
    searxng = os.getenv("SEARXNG_BASE_URL", "").strip()
    if searxng:
        return SearxNGProvider(client, searxng)
    serper_key = os.getenv("SERPER_API_KEY", "").strip()
    if serper_key:
        return SerperProvider(client, serper_key)
    return None


def _seed_domains_from_env() -> list[str]:
    value = os.getenv("SEED_DOMAINS", "").strip()
    if not value:
        return []
    domains = []
    for item in value.split(","):
        normalized = normalize_domain(item.strip())
        if normalized:
            domains.append(normalized)
    return sorted(set(domains))


def _discovery_config_from_env() -> DiscoveryConfig:
    queries_value = os.getenv("DISCOVERY_QUERIES", "")
    directory_value = os.getenv("DISCOVERY_DIRECTORIES", "")
    config = DiscoveryConfig()
    if queries_value:
        config.search_queries = [q.strip() for q in queries_value.split("|") if q.strip()]
    if directory_value:
        config.directory_urls = [u.strip() for u in directory_value.split(",") if u.strip()]
    return config


if __name__ == "__main__":
    asyncio.run(main())
