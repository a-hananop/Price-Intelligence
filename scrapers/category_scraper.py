from __future__ import annotations

from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup


_CATEGORY_HINTS = (
    "category",
    "product-category",
    "collections",
    "shop",
    "store",
    "products",
    "mobile",
    "mobiles",
    "laptop",
    "laptops",
    "tablet",
    "tablets",
    "tv",
    "television",
    "appliance",
    "smartwatch",
    "watch",
    "camera",
    "audio",
    "accessor",
    "gaming",
    "console",
)


def _same_domain(url: str, base_url: str) -> bool:
    base = urlparse(base_url)
    target = urlparse(url)
    return target.netloc == "" or target.netloc == base.netloc


def _normalize_url(href: str, base_url: str) -> str:
    if not href:
        return ""
    return urljoin(base_url, href)


def extract_category_links(html: str, base_url: str, limit: int = 50) -> list[str]:
    soup = BeautifulSoup(html or "", "lxml")
    links: list[str] = []
    seen = set()
    for a in soup.select("a[href]"):
        href = a.get("href") or ""
        if not href:
            continue
        lowered = href.strip().lower()
        if lowered.startswith(("javascript:", "mailto:", "tel:", "#")):
            continue
        parsed = urlparse(href)
        path = (parsed.path or "").lower()
        query = (parsed.query or "").lower()
        if not path or path == "/":
            continue
        haystack = f"{path}?{query}" if query else path
        if not any(hint in haystack for hint in _CATEGORY_HINTS):
            continue
        full = _normalize_url(href, base_url)
        if not full or full in seen:
            continue
        if not _same_domain(full, base_url):
            continue
        seen.add(full)
        links.append(full)
        if len(links) >= limit:
            break
    return links
