from __future__ import annotations

from typing import Any

class PlaywrightRenderer:
    def __init__(
        self,
        *,
        headless: bool = True,
        timeout_ms: int = 30000,
        wait_until: str = "networkidle",
        block_resources: bool = True,
    ) -> None:
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.wait_until = wait_until
        self.block_resources = block_resources
        self._playwright: Any | None = None
        self._browser: Any | None = None

    async def start(self) -> None:
        if self._browser:
            return
        from playwright.async_api import async_playwright

        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=self.headless)

    async def render(self, url: str) -> str:
        await self.start()
        if not self._browser:
            raise RuntimeError("Playwright browser not available")
        context = await self._browser.new_context()
        if self.block_resources:
            await context.route("**/*", self._route)
        page = await context.new_page()
        try:
            await page.goto(url, wait_until=self.wait_until, timeout=self.timeout_ms)
            html = await page.content()
            return html
        finally:
            await page.close()
            await context.close()

    async def close(self) -> None:
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None

    async def _route(self, route, request) -> None:
        if request.resource_type in {"image", "media", "font"}:
            await route.abort()
        else:
            await route.continue_()
