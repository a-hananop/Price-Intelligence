from __future__ import annotations

from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup


_PRODUCT_LINK_SELECTORS = [
    "a.product-link",
    "a.product-item-link",
    ".product a",
    ".product-item a",
    ".product-card a",
    "a[data-product-url]",
    "a[href*='/product']",
    "a[href*='/products']",
    "a[href*='/item']",
    "a[href*='/p/']",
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
    soup = BeautifulSoup(html or "", "lxml")
    links: list[str] = []
    seen = set()
    for selector in _PRODUCT_LINK_SELECTORS:
        for a in soup.select(selector):
            href = a.get("href") or ""
            if not href:
                continue
            lowered = href.strip().lower()
            if lowered.startswith(("javascript:", "mailto:", "tel:", "#")):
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
    for a in soup.select("a[href]"):
        href = a.get("href") or ""
        if not href:
            continue
        lowered = href.strip().lower()
        if lowered.startswith(("javascript:", "mailto:", "tel:", "#")):
            continue
        full = _normalize_url(href, base_url)
        if not full or full in seen:
            continue
        if not _same_domain(full, base_url):
            continue
        if not _looks_like_product_url(full):
            continue
        seen.add(full)
        links.append(full)
        if len(links) >= limit:
            return links
    return links


def extract_pagination_links(html: str, base_url: str, limit: int = 5) -> list[str]:
    soup = BeautifulSoup(html or "", "lxml")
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


def _is_product_url(url: str) -> bool:
    if not url:
        return False
    path = urlparse(url).path.lower()
    return any(token in path for token in ("/product", "/products", "_products", "/p/", "/item", "/buy", "/shop"))


def _looks_like_product_url(url: str) -> bool:
    if not url:
        return False
    parsed = urlparse(url)
    path = parsed.path.lower()
    if not path or path == "/":
        return False
    if any(path.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg", ".pdf")):
        return False
    if any(token in path for token in ("/cart", "/checkout", "/account", "/login", "/signup", "/search", "/compare", "/wishlist", "/blog", "/news", "/help", "/support", "/contact", "/faq", "/privacy", "/terms")):
        return False
    slug = path.strip("/").split("/")[-1]
    if len(slug) < 4:
        return False
    if any(ch.isdigit() for ch in slug) or "-" in slug:
        return True
    return False


def extract_sitemap_product_links(xml_text: str, base_url: str, limit: int = 200) -> list[str]:
    if not xml_text:
        return []
    soup = BeautifulSoup(xml_text or "", "xml")
    links: list[str] = []
    seen = set()
    raw_links: list[str] = []
    for loc in soup.find_all("loc"):
        href = (loc.text or "").strip()
        if not href:
            continue
        if not _same_domain(href, base_url):
            continue
        if href in seen:
            continue
        seen.add(href)
        raw_links.append(href)
        if len(raw_links) >= limit:
            break
    product_links = [href for href in raw_links if _is_product_url(href)]
    if product_links:
        return product_links[:limit]
    return raw_links[:limit]
