from __future__ import annotations

import asyncio
import os
import time

import asyncpg  # type: ignore
from dotenv import load_dotenv

from crawler.async_engine import AsyncCrawler, CrawlerSettings
from discovery.domain_validator import DomainValidator, is_blocked_domain, normalize_domain
from discovery.pk_store_discovery import DiscoveryConfig, PkStoreDiscovery, SearchProvider, SerperProvider, SearxNGProvider
from network.headers import HeadersFactory
from network.http_client import AsyncHttpClient
from network.proxy_pool import ProxyPool
from pipeline.storage import build_storage
from rendering.playwright_renderer import PlaywrightRenderer
from utils.logger import get_logger


logger = get_logger("run_crawler")


async def run(seed_domains: list[str] | None = None) -> None:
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

    try:
        validator = DomainValidator(client)
        provider = _build_search_provider(client)

        discovery = PkStoreDiscovery(
            client,
            validator,
            storage=storage,
            provider=provider,
            config=_discovery_config_from_env(),
        )

        seed_domains = seed_domains or _seed_domains_from_env()
        if seed_domains:
            seed_domains = [normalize_domain(d) for d in seed_domains if d]
            seed_domains = [d for d in seed_domains if d and not is_blocked_domain(d)]
        if not seed_domains:
            logger.info("Running discovery")
            seed_domains = await discovery.discover()

        crawler = AsyncCrawler(client, storage, settings=CrawlerSettings.from_env(), manage_storage=False)
        await crawler.run(seed_domains)
    except Exception as exc:
        logger.error("Crawler run failed: %s", exc)
    finally:
        await storage.close()
        await client.close()


async def main() -> None:
    load_dotenv()
    await _test_postgres_connection()
    await ensure_products_table()
    print("[INFO] Starting crawler cycle")
    await daily_scheduler()


async def daily_scheduler() -> None:
    interval_seconds = float(os.getenv("CRAWLER_DAILY_INTERVAL_SECONDS", str(24 * 60 * 60)))
    lock = asyncio.Lock()
    while True:
        started = time.monotonic()
        if lock.locked():
            logger.warning("Crawler already running, skipping this cycle")
        else:
            async with lock:
                try:
                    await run()
                except Exception as exc:
                    logger.error("Crawler cycle failed: %s", exc)
        elapsed = time.monotonic() - started
        sleep_for = max(0.0, interval_seconds - elapsed)
        await asyncio.sleep(sleep_for)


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
    domains: list[str] = []
    if value:
        for item in value.split(","):
            normalized = normalize_domain(item.strip())
            if normalized:
                domains.append(normalized)
    if not domains:
        defaults = [
            "priceoye.pk",
            "telemart.pk",
            "homeshopping.pk",
            "shopon.pk",
            "alfatah.pk",
            "daraz.pk",
        ]
        domains.extend(defaults)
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


async def _test_postgres_connection() -> None:
    load_dotenv()
    dsn = os.getenv("POSTGRES_DSN", "").strip()
    if not dsn:
        raise RuntimeError("POSTGRES_DSN is not set")
    try:
        conn = await asyncpg.connect(dsn, ssl=False)
        await conn.execute("SELECT 1")
        await conn.close()
        print("[INFO] PostgreSQL connection verified")
    except Exception as exc:
        print(f"[ERROR] PostgreSQL connection failed: {exc}")
        raise


async def ensure_products_table() -> None:
    load_dotenv()
    dsn = os.getenv("POSTGRES_DSN", "").strip()
    if not dsn:
        raise RuntimeError("POSTGRES_DSN is not set")
    conn = await asyncpg.connect(dsn, ssl=False)
    try:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS products (
                id SERIAL PRIMARY KEY,
                domain TEXT,
                product_name TEXT,
                product_url TEXT,
                price NUMERIC,
                currency TEXT,
                image_url TEXT,
                scraped_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        print("[INFO] Products table ready")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
