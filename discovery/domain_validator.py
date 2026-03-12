from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import urlparse

import aiohttp
import tldextract
from bs4 import BeautifulSoup

from network.http_client import AsyncHttpClient
from utils.logger import get_logger


logger = get_logger("discovery.domain_validator")
REQUEST_SEMAPHORE = asyncio.Semaphore(20)

BLOCKED_DOMAINS = (
    "x.com",
    "twitter.com",
    "facebook.com",
    "instagram.com",
    "youtube.com",
    "linkedin.com",
    "tiktok.com",
    "wikipedia.org",
    "google.com",
    "yahoo.com",
    "bing.com",
    "duckduckgo.com",
    "baidu.com",
    "amazon.com",
    "lazada.com",
    "apple.com",
    "philips.com",
    "bmj.com",
    "signia.net",
    "upv.es",
)

_ECOM_KEYWORDS = (
    "add to cart",
    "buy now",
    "checkout",
    "shopping cart",
    "cart",
    "order now",
    "in stock",
)
_CART_KEYWORDS = (
    "add to cart",
    "buy now",
    "add-to-cart",
)

_PRICE_RE = re.compile(r"\b\d{2,3}(?:,\d{3})*(?:\.\d{2})?\b")
_CURRENCY_RE = re.compile(r"(PKR|Rs\.?|Rupees|\u20A8)", re.IGNORECASE)
_MAX_SITEMAP_URLS = 200
_MAX_PRODUCT_PAGES = 5
_MAX_XML_SIZE = 1_000_000

_extract = tldextract.TLDExtract(suffix_list_urls=None)


@dataclass
class DomainValidationResult:
    domain: str
    url: str
    is_valid: bool
    reason: str
    signals: dict[str, object]


def normalize_domain(value: str) -> str:
    if not value:
        return ""
    raw = value.strip()
    if "://" in raw:
        host = urlparse(raw).netloc
    else:
        host = raw.split("/")[0]
    host = host.lower()
    if host.startswith("www."):
        host = host[4:]
    extracted = _extract(host)
    if extracted.domain and extracted.suffix:
        return f"{extracted.domain}.{extracted.suffix}"
    return host


def is_blocked_domain(domain: str) -> bool:
    if not domain:
        return True
    lowered = domain.lower()
    return any(blocked in lowered for blocked in BLOCKED_DOMAINS)


def is_pk_domain(domain: str) -> bool:
    if not domain:
        return False
    result = _extract(domain)
    return result.suffix.endswith("pk")

def _detect_platform(html_lower: str) -> tuple[str, bool, bool, bool]:
    shopify = (
        "cdn.shopify.com" in html_lower
        or "shopify-payment-button" in html_lower
        or "shopify.theme" in html_lower
    )
    woo = (
        "wp-content/plugins/woocommerce" in html_lower
        or "class=\"woocommerce\"" in html_lower
        or "class='woocommerce'" in html_lower
    )
    magento = (
        "mage.cookies" in html_lower
        or "mage/datapost" in html_lower
        or "magento-init" in html_lower
    )
    platform = ""
    if shopify:
        platform = "shopify"
    elif woo:
        platform = "woocommerce"
    elif magento:
        platform = "magento"
    return platform, shopify, woo, magento


def _looks_like_xml(text: str) -> bool:
    head = text.lstrip().lower()[:200]
    return (
        head.startswith("<?xml")
        or "<urlset" in head
        or "<sitemapindex" in head
        or "<rss" in head
    )


def _extract_signals(html: str) -> dict[str, bool | str]:
    if not html:
        return {
            "platform": "",
            "has_keywords": False,
            "has_currency": False,
            "has_price_pattern": False,
            "has_price": False,
            "has_add_to_cart": False,
            "shopify_detected": False,
            "woocommerce_detected": False,
            "magento_detected": False,
            "has_schema": False,
            "product_url_pattern": False,
        }
    parser = "xml" if _looks_like_xml(html) else "lxml"
    soup = BeautifulSoup(html or "", parser)
    text = " ".join(soup.get_text(" ", strip=True).lower().split())
    html_lower = (html or "").lower()
    has_keywords = any(word in text for word in _ECOM_KEYWORDS)
    has_currency = bool(_CURRENCY_RE.search(text))
    has_price_pattern = bool(_PRICE_RE.search(text))
    has_price = has_price_pattern and has_currency
    has_add_to_cart = any(word in text for word in _CART_KEYWORDS)
    platform, shopify, woo, magento = _detect_platform(html_lower)
    has_schema = False
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        script_text = script.get_text(" ", strip=True)
        if script_text and "Product" in script_text:
            has_schema = True
            break
    product_url_pattern = "/product" in html_lower or "/products" in html_lower or "/item" in html_lower
    return {
        "platform": platform,
        "has_keywords": has_keywords,
        "has_currency": has_currency,
        "has_price_pattern": has_price_pattern,
        "has_price": has_price,
        "has_add_to_cart": has_add_to_cart,
        "shopify_detected": shopify,
        "woocommerce_detected": woo,
        "magento_detected": magento,
        "has_schema": has_schema,
        "product_url_pattern": product_url_pattern,
    }


def _score_signals(signals: dict[str, bool | str]) -> int:
    score = 0
    if signals.get("has_currency"):
        score += 1
    if signals.get("has_price_pattern"):
        score += 2
    if signals.get("has_add_to_cart"):
        score += 3
    if signals.get("shopify_detected"):
        score += 2
    if signals.get("woocommerce_detected"):
        score += 2
    return score


def _signal_strength(signals: dict[str, bool | str]) -> int:
    keys = (
        "has_price_pattern",
        "has_add_to_cart",
        "has_schema",
        "product_url_pattern",
        "sitemap_has_products",
    )
    return sum(1 for key in keys if signals.get(key))


def _merge_signals(base: dict[str, bool | str], extra: dict[str, bool | str]) -> dict[str, bool | str]:
    merged = dict(base)
    for key, value in extra.items():
        if isinstance(value, bool):
            merged[key] = bool(merged.get(key)) or value
        elif key == "platform":
            if not merged.get("platform") and value:
                merged[key] = value
        else:
            merged[key] = value
    return merged


def _parse_sitemap_urls(xml_text: str) -> list[str]:
    if not xml_text:
        return []
    if len(xml_text) > _MAX_XML_SIZE:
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


class DomainValidator:
    def __init__(self, client: AsyncHttpClient) -> None:
        self.client = client

    async def validate(self, domain: str) -> DomainValidationResult:
        normalized = normalize_domain(domain)
        if not normalized:
            return DomainValidationResult(domain=domain, url="", is_valid=False, reason="empty", signals={})
        if is_blocked_domain(normalized):
            return DomainValidationResult(
                domain=normalized,
                url=f"https://{normalized}",
                is_valid=False,
                reason="blocked_domain",
                signals={},
            )

        pk_domain = is_pk_domain(normalized)

        for scheme in ("https", "http"):
            url = f"{scheme}://{normalized}"
            try:
                result = await self._fetch_with_retry(url, allow_statuses=(403, 401))
                signals = _extract_signals(result.text)
                sitemap_signals, product_urls = await self._sitemap_signals(normalized, scheme)
                signals = _merge_signals(signals, sitemap_signals)
                if product_urls:
                    product_signals = await self._product_page_signals(product_urls)
                    signals = _merge_signals(signals, product_signals)
                    signals["product_page_detected"] = bool(
                        product_signals.get("has_add_to_cart") or product_signals.get("has_price_pattern")
                    )
                signals["sitemap_found"] = bool(sitemap_signals.get("sitemap_found"))
                score = _score_signals(signals)
                strength = _signal_strength(signals)
                signals["score"] = score
                signals["signal_strength"] = strength
                if not pk_domain and not signals.get("has_currency"):
                    return DomainValidationResult(
                        domain=normalized,
                        url=result.final_url or url,
                        is_valid=False,
                        reason="non_pk_no_pkr",
                        signals=signals,
                    )
                if score >= 6 or signals.get("has_add_to_cart"):
                    return DomainValidationResult(
                        domain=normalized,
                        url=result.final_url or url,
                        is_valid=True,
                        reason="ok",
                        signals=signals,
                    )
                return DomainValidationResult(
                    domain=normalized,
                    url=result.final_url or url,
                    is_valid=False,
                    reason="score_below_threshold",
                    signals=signals,
                )
            except Exception as exc:
                logger.debug("Validation failed for %s: %s", url, exc)
                continue

        return DomainValidationResult(
            domain=normalized,
            url=f"https://{normalized}",
            is_valid=False,
            reason="unreachable",
            signals={},
        )

    async def _fetch_with_retry(self, url: str, *, allow_statuses: tuple[int, ...] = ()) -> Any:
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                async with REQUEST_SEMAPHORE:
                    return await self.client.fetch(url, allow_statuses=allow_statuses)
            except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionResetError) as exc:
                last_exc = exc
                if attempt >= 2:
                    raise
                await asyncio.sleep(2 ** attempt)
        raise last_exc or RuntimeError("fetch failed")

    async def _sitemap_signals(self, domain: str, scheme: str) -> tuple[dict[str, bool | str], list[str]]:
        signals: dict[str, bool | str] = {}
        sitemap_urls: list[str] = []
        sitemap_candidates = [
            f"{scheme}://{domain}/sitemap.xml",
            f"{scheme}://{domain}/sitemap_index.xml",
        ]
        for sitemap_url in sitemap_candidates:
            try:
                xml_text = await self._fetch_sitemap_once(sitemap_url)
                if not xml_text:
                    continue
                urls = _parse_sitemap_urls(xml_text)
                if urls:
                    sitemap_urls.extend(urls)
            except Exception:
                continue
            if len(sitemap_urls) >= _MAX_SITEMAP_URLS:
                break

        sitemap_urls = sitemap_urls[:_MAX_SITEMAP_URLS]
        signals["sitemap_found"] = bool(sitemap_urls)
        product_urls = [u for u in sitemap_urls if _is_product_url(u)]
        signals["product_url_pattern"] = bool(product_urls)
        signals["sitemap_has_products"] = bool(product_urls)
        if not product_urls and sitemap_urls:
            product_urls = sitemap_urls[:_MAX_PRODUCT_PAGES]
        return signals, product_urls[:_MAX_PRODUCT_PAGES]

    async def _fetch_sitemap_once(self, url: str) -> str:
        if url.lower().endswith(".xml.gz"):
            return ""
        try:
            async with REQUEST_SEMAPHORE:
                result = await self.client.fetch(url, allow_statuses=(403, 401, 404), retry=False)
            if not result.text:
                return ""
            if len(result.text) > _MAX_XML_SIZE:
                return ""
            return result.text
        except Exception:
            return ""

    async def _product_page_signals(self, urls: Iterable[str]) -> dict[str, bool | str]:
        merged: dict[str, bool | str] = {}
        for url in urls:
            try:
                result = await self._fetch_with_retry(url, allow_statuses=(403, 401, 404))
                if not result.text:
                    continue
                merged = _merge_signals(merged, _extract_signals(result.text))
            except Exception:
                continue
        return merged
