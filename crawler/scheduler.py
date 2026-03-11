from __future__ import annotations

import asyncio
from dataclasses import dataclass

from utils.logger import get_logger


logger = get_logger("crawler.scheduler")


@dataclass
class CrawlTask:
    url: str
    task_type: str
    domain: str
    depth: int = 0
    category: str = ""
    render: bool = False


class Scheduler:
    def __init__(
        self,
        *,
        max_tasks_per_domain: int = 1500,
        max_failures: int = 10,
        max_depth: int = 4,
    ) -> None:
        self.queue: asyncio.Queue[CrawlTask] = asyncio.Queue()
        self.seen_tasks: set[str] = set()
        self.domain_counts: dict[str, int] = {}
        self.domain_failures: dict[str, int] = {}
        self.blocked_domains: set[str] = set()
        self.max_tasks_per_domain = max_tasks_per_domain
        self.max_failures = max_failures
        self.max_depth = max_depth

    async def enqueue(self, task: CrawlTask) -> None:
        if not task.url:
            return
        if task.domain in self.blocked_domains:
            return
        if task.depth > self.max_depth:
            return
        key = self._task_key(task)
        if key in self.seen_tasks:
            return
        count = self.domain_counts.get(task.domain, 0)
        if count >= self.max_tasks_per_domain:
            return
        self.seen_tasks.add(key)
        self.domain_counts[task.domain] = count + 1
        await self.queue.put(task)

    async def next_task(self) -> CrawlTask:
        return await self.queue.get()

    def task_done(self) -> None:
        self.queue.task_done()

    async def join(self) -> None:
        await self.queue.join()

    def mark_failure(self, domain: str) -> None:
        failures = self.domain_failures.get(domain, 0) + 1
        self.domain_failures[domain] = failures
        if failures >= self.max_failures:
            self.blocked_domains.add(domain)
            logger.warning("Domain %s blacklisted after %s failures", domain, failures)

    def is_blocked(self, domain: str) -> bool:
        return domain in self.blocked_domains

    @staticmethod
    def _task_key(task: CrawlTask) -> str:
        if task.task_type == "product":
            return f"{task.url}|render={int(task.render)}"
        return task.url
