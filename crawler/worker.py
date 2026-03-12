from __future__ import annotations

import asyncio
from dataclasses import dataclass

from crawler.scheduler import CrawlTask, Scheduler
from network.http_client import AsyncHttpClient
from pipeline.storage import StorageBackend
from scrapers.category_scraper import extract_category_links
from scrapers.product_scraper import extract_pagination_links, extract_product_links, extract_sitemap_product_links
from scrapers.universal_parser import parse_product
from utils.logger import get_logger
from utils.rate_limit import DomainRateLimiter


logger = get_logger("crawler.worker")


@dataclass
class WorkerConfig:
    max_list_pages: int = 5
    max_products_per_domain: int = 200
    render_js: bool = False
    render_on_fail: bool = True


async def run_worker(
    name: str,
    scheduler: Scheduler,
    client: AsyncHttpClient,
    limiter: DomainRateLimiter,
    storage: StorageBackend,
    config: WorkerConfig,
    product_counts: dict[str, int],
    product_lock: asyncio.Lock,
) -> None:
    while True:
        task = await scheduler.next_task()
        try:
            if scheduler.is_blocked(task.domain):
                continue
            async with limiter.limit(task.domain):
                if task.task_type == "sitemap":
                    allow_statuses = (401, 403, 404)
                elif task.task_type in {"category", "listing", "seed"}:
                    allow_statuses = (404,)
                else:
                    allow_statuses = ()
                response = await client.fetch(task.url, render=task.render, allow_statuses=allow_statuses)
            limiter.report(task.domain, response.status)

            if task.task_type == "seed":
                await _handle_seed(task, response.text, scheduler, config)
            elif task.task_type == "sitemap":
                await _handle_sitemap(task, response.text, scheduler, config, product_counts, product_lock)
            elif task.task_type in {"category", "listing"}:
                await _handle_listing(task, response.text, scheduler, config, product_counts, product_lock)
            elif task.task_type == "product":
                await _handle_product(task, response.text, scheduler, storage, config)
        except Exception as exc:
            status = getattr(exc, "status", None)
            if status is not None:
                limiter.report(task.domain, status)
            scheduler.mark_failure(task.domain)
            logger.debug("Worker %s failed %s: %s", name, task.url, exc)
        finally:
            scheduler.task_done()


async def _handle_seed(
    task: CrawlTask,
    html: str,
    scheduler: Scheduler,
    config: WorkerConfig,
) -> None:
    categories = extract_category_links(html, task.url)
    if not categories:
        await scheduler.enqueue(CrawlTask(url=task.url, task_type="listing", domain=task.domain, depth=task.depth))
        return

    for url in categories:
        await scheduler.enqueue(
            CrawlTask(url=url, task_type="category", domain=task.domain, depth=task.depth + 1)
        )


async def _handle_listing(
    task: CrawlTask,
    html: str,
    scheduler: Scheduler,
    config: WorkerConfig,
    product_counts: dict[str, int],
    product_lock: asyncio.Lock,
) -> None:
    product_links = extract_product_links(html, task.url)
    await _schedule_products(task, product_links, scheduler, config, product_counts, product_lock)

    next_pages = extract_pagination_links(html, task.url, limit=config.max_list_pages)
    for url in next_pages:
        await scheduler.enqueue(
            CrawlTask(url=url, task_type="listing", domain=task.domain, depth=task.depth + 1)
        )


async def _handle_sitemap(
    task: CrawlTask,
    xml_text: str,
    scheduler: Scheduler,
    config: WorkerConfig,
    product_counts: dict[str, int],
    product_lock: asyncio.Lock,
) -> None:
    links = extract_sitemap_product_links(xml_text, task.url, limit=config.max_products_per_domain)
    if not links:
        return
    xml_links = [url for url in links if url.lower().endswith((".xml", ".xml.gz"))]
    if xml_links and len(xml_links) == len(links):
        for url in xml_links:
            await scheduler.enqueue(
                CrawlTask(url=url, task_type="sitemap", domain=task.domain, depth=task.depth + 1)
            )
        return
    product_links = []
    listing_links = []
    for url in links:
        path = url.lower()
        if any(token in path for token in ("/product", "/products", "_products", "/p/", "/item", "/buy")) or path.endswith(".html"):
            product_links.append(url)
        else:
            listing_links.append(url)

    if listing_links:
        for url in listing_links[: config.max_list_pages]:
            await scheduler.enqueue(
                CrawlTask(url=url, task_type="listing", domain=task.domain, depth=task.depth + 1)
            )
    if product_links:
        await _schedule_products(task, product_links, scheduler, config, product_counts, product_lock)


async def _handle_product(
    task: CrawlTask,
    html: str,
    scheduler: Scheduler,
    storage: StorageBackend,
    config: WorkerConfig,
) -> None:
    parsed = parse_product(html, task.url, task.domain)
    if parsed and (parsed.price is None or parsed.price <= 0):
        if config.render_js and config.render_on_fail and not task.render:
            await scheduler.enqueue(
                CrawlTask(url=task.url, task_type="product", domain=task.domain, depth=task.depth, render=True)
            )
        return
    if not parsed and config.render_js and config.render_on_fail and not task.render:
        await scheduler.enqueue(
            CrawlTask(url=task.url, task_type="product", domain=task.domain, depth=task.depth, render=True)
        )
        return
    if not parsed:
        return

    await storage.save_product(
        {
            "name": parsed.name,
            "price": parsed.price,
            "currency": parsed.currency,
            "url": parsed.url,
            "store": parsed.store,
            "category": parsed.category,
            "image": parsed.image,
            "image_url": parsed.image,
            "domain": task.domain,
            "city": parsed.city,
            "address": parsed.address,
            "phone": parsed.phone,
        }
    )


async def _schedule_products(
    task: CrawlTask,
    links: list[str],
    scheduler: Scheduler,
    config: WorkerConfig,
    product_counts: dict[str, int],
    product_lock: asyncio.Lock,
) -> None:
    if not links:
        return

    async with product_lock:
        current = product_counts.get(task.domain, 0)
        remaining = max(0, config.max_products_per_domain - current)
        if remaining <= 0:
            return
        selected = links[:remaining]
        product_counts[task.domain] = current + len(selected)

    for url in selected:
        await scheduler.enqueue(
            CrawlTask(url=url, task_type="product", domain=task.domain, depth=task.depth + 1)
        )
