from __future__ import annotations

import asyncio
import os
from urllib.parse import urljoin
from dataclasses import dataclass

from crawler.scheduler import CrawlTask, Scheduler
from crawler.worker import WorkerConfig, run_worker
from network.http_client import AsyncHttpClient
from pipeline.storage import StorageBackend
from utils.logger import get_logger
from utils.rate_limit import DomainRateLimiter


logger = get_logger("crawler.async_engine")


@dataclass
class CrawlerSettings:
    max_concurrency: int = 500
    per_domain_concurrency: int = 2
    max_tasks_per_domain: int = 1500
    max_failures_per_domain: int = 10
    max_depth: int = 4
    max_list_pages: int = 5
    max_products_per_domain: int = 200
    render_js: bool = False
    render_on_fail: bool = True

    @classmethod
    def from_env(cls) -> "CrawlerSettings":
        return cls(
            max_concurrency=int(os.getenv("CRAWLER_CONCURRENCY", "500")),
            per_domain_concurrency=int(os.getenv("CRAWLER_PER_DOMAIN_CONCURRENCY", "2")),
            max_tasks_per_domain=int(os.getenv("CRAWLER_MAX_TASKS_PER_DOMAIN", "1500")),
            max_failures_per_domain=int(os.getenv("CRAWLER_MAX_FAILURES", "10")),
            max_depth=int(os.getenv("CRAWLER_MAX_DEPTH", "4")),
            max_list_pages=int(os.getenv("CRAWLER_MAX_LIST_PAGES", "5")),
            max_products_per_domain=int(os.getenv("CRAWLER_MAX_PRODUCTS", "200")),
            render_js=os.getenv("CRAWLER_RENDER_JS", "false").lower() == "true",
            render_on_fail=os.getenv("CRAWLER_RENDER_ON_FAIL", "true").lower() == "true",
        )


class AsyncCrawler:
    def __init__(
        self,
        client: AsyncHttpClient,
        storage: StorageBackend,
        settings: CrawlerSettings | None = None,
        *,
        manage_storage: bool = True,
    ) -> None:
        self.client = client
        self.storage = storage
        self.settings = settings or CrawlerSettings()
        self.manage_storage = manage_storage
        self.scheduler = Scheduler(
            max_tasks_per_domain=self.settings.max_tasks_per_domain,
            max_failures=self.settings.max_failures_per_domain,
            max_depth=self.settings.max_depth,
        )
        self.limiter = DomainRateLimiter(
            per_domain_concurrency=self.settings.per_domain_concurrency,
        )
        self.product_counts: dict[str, int] = {}
        self.product_lock = asyncio.Lock()

    async def run(self, domains: list[str]) -> None:
        if not domains:
            logger.warning("No domains to crawl")
            return

        await self.client.start()
        if self.manage_storage:
            await self.storage.init()

        for domain in domains:
            seed_url = _normalize_seed(domain)
            await self.scheduler.enqueue(
                CrawlTask(url=seed_url, task_type="seed", domain=_domain_from_url(seed_url))
            )
            base = seed_url if seed_url.endswith("/") else f"{seed_url}/"
            for path, task_type in (
                ("sitemap.xml", "sitemap"),
                ("products", "listing"),
                ("collections", "listing"),
                ("shop", "listing"),
            ):
                await self.scheduler.enqueue(
                    CrawlTask(url=urljoin(base, path), task_type=task_type, domain=_domain_from_url(seed_url), depth=1)
                )

        worker_config = WorkerConfig(
            max_list_pages=self.settings.max_list_pages,
            max_products_per_domain=self.settings.max_products_per_domain,
            render_js=self.settings.render_js,
            render_on_fail=self.settings.render_on_fail,
        )

        workers = [
            asyncio.create_task(
                run_worker(
                    f"worker-{i}",
                    self.scheduler,
                    self.client,
                    self.limiter,
                    self.storage,
                    worker_config,
                    self.product_counts,
                    self.product_lock,
                )
            )
            for i in range(self.settings.max_concurrency)
        ]

        try:
            await self.scheduler.join()
        finally:
            for worker in workers:
                worker.cancel()
            if self.manage_storage:
                await self.storage.close()
            await self.client.close()


def _normalize_seed(domain: str) -> str:
    if domain.startswith("http://") or domain.startswith("https://"):
        return domain
    return f"https://{domain}"


def _domain_from_url(url: str) -> str:
    if "//" not in url:
        return url
    return url.split("//", 1)[1].split("/", 1)[0]
