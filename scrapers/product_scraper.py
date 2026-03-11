from __future__ import annotations

from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup


_PRODUCT_LINK_SELECTORS = [
    "a.product-link",
    "a.product-item-link",
    ".product a",
    ".product-item a",
    ".product-card a",
    "a[href*='/product']",
    "a[href*='/products']",
]

_PAGINATION_SELECTORS = [
    "a.next",
    "a[rel='next']",
    "li.next a",
    "a.page-next",
    "a[href*='page=']",
]


def _normalize_url(href: str, base_url: str) -> str:
    if not href:
        return ""
    return urljoin(base_url, href)


def _same_domain(url: str, base_url: str) -> bool:
    base = urlparse(base_url)
    target = urlparse(url)
    return target.netloc == "" or target.netloc == base.netloc


def extract_product_links(html: str, base_url: str, limit: int = 80) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    links: list[str] = []
    seen = set()
    for selector in _PRODUCT_LINK_SELECTORS:
        for a in soup.select(selector):
            href = a.get("href") or ""
            if not href:
                continue
            full = _normalize_url(href, base_url)
            if not full or full in seen:
                continue
            if not _same_domain(full, base_url):
                continue
            seen.add(full)
            links.append(full)
            if len(links) >= limit:
                return links
    return links


def extract_pagination_links(html: str, base_url: str, limit: int = 5) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    links: list[str] = []
    seen = set()
    for selector in _PAGINATION_SELECTORS:
        for a in soup.select(selector):
            href = a.get("href") or ""
            if not href:
                continue
            full = _normalize_url(href, base_url)
            if not full or full in seen:
                continue
            if not _same_domain(full, base_url):
                continue
            seen.add(full)
            links.append(full)
            if len(links) >= limit:
                return links
    return links
