from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from scraper.http_client import HttpClient
from scraper.parser import ParsedProduct, extract_first_attr, extract_first_text, parse_price
from utils.logger import get_logger


logger = get_logger("scraper.crawler")


@dataclass
class ListingSelectors:
    product_link: list[str] = field(default_factory=lambda: [
        "a.product-link",
        "a.product-item-link",
        ".product a",
        ".product-item a",
        ".product-card a",
        "a[href*='/product/']",
        "a[href*='/products/']",
    ])


@dataclass
class ProductSelectors:
    name: list[str] = field(default_factory=lambda: [
        "h1",
        ".product-title",
        ".product-name",
        ".summary h1",
        "meta[property='og:title']",
    ])
    price: list[str] = field(default_factory=lambda: [
        ".price",
        ".product-price",
        ".amount",
        ".sale-price",
        "meta[property='product:price:amount']",
    ])
    image: list[str] = field(default_factory=lambda: [
        "meta[property='og:image']",
        ".product img",
        ".product-image img",
        "img",
    ])


@dataclass
class SiteConfig:
    name: str
    base_url: str
    category_urls: list[str] = field(default_factory=list)
    listing_selectors: ListingSelectors = field(default_factory=ListingSelectors)
    product_selectors: ProductSelectors = field(default_factory=ProductSelectors)
    max_categories: int = 5
    max_list_pages: int = 3
    max_products: int = 30


def _normalize_url(url: str, base: str) -> str:
    if not url:
        return ""
    return urljoin(base, url)


def _discover_category_links(html: str, base_url: str, limit: int) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    links = []
    seen = set()
    for a in soup.select("a[href]"):
        href = a.get("href") or ""
        if not href:
            continue
        if any(key in href for key in ("category", "product-category", "collections", "shop")):
            full = _normalize_url(href, base_url)
            if full and full not in seen:
                seen.add(full)
                links.append(full)
        if len(links) >= limit:
            break
    return links


def _extract_product_links(html: str, base_url: str, selectors: ListingSelectors, limit: int) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    links: list[str] = []
    seen = set()
    for selector in selectors.product_link:
        for a in soup.select(selector):
            href = a.get("href") or ""
            if not href:
                continue
            full = _normalize_url(href, base_url)
            if not full or full in seen:
                continue
            seen.add(full)
            links.append(full)
            if len(links) >= limit:
                return links
    return links


def _parse_product_page(html: str, url: str, selectors: ProductSelectors) -> ParsedProduct | None:
    soup = BeautifulSoup(html, "html.parser")

    name = extract_first_text(soup, selectors.name)
    if not name:
        return None

    price_text = extract_first_text(soup, selectors.price)
    if not price_text:
        # try meta tag content for price
        price_text = extract_first_attr(soup, ["meta[property='product:price:amount']"], "content")
    price = parse_price(price_text)

    image = extract_first_attr(soup, selectors.image, "content")
    if not image:
        image = extract_first_attr(soup, selectors.image, "src")
    if image:
        image = _normalize_url(image, url)

    return ParsedProduct(name=name, price=price, image=image or "", url=url)


def crawl_site(site: SiteConfig, client: HttpClient) -> list[dict]:
    """
    Generic crawl pipeline:
    seed -> categories -> list pages -> product pages -> parse
    """
    if not site.base_url:
        return []

    try:
        seed_resp = client.get(site.base_url)
        seed_resp.raise_for_status()
        seed_html = seed_resp.text
    except Exception as exc:
        logger.warning("%s seed fetch failed: %s", site.name, exc)
        return []

    category_urls = list(site.category_urls)
    if not category_urls:
        category_urls = _discover_category_links(seed_html, site.base_url, site.max_categories)

    if not category_urls:
        category_urls = [site.base_url]

    products: list[dict] = []
    seen_products = set()

    for category_url in category_urls[: site.max_categories]:
        logger.info("Crawling category page: %s", category_url)
        try:
            resp = client.get(category_url)
            resp.raise_for_status()
        except Exception as exc:
            logger.warning("Category fetch failed (%s): %s", category_url, exc)
            continue

        product_links = _extract_product_links(resp.text, site.base_url, site.listing_selectors, site.max_products)
        if not product_links:
            continue

        for product_url in product_links:
            if product_url in seen_products:
                continue
            seen_products.add(product_url)
            if len(products) >= site.max_products:
                break
            try:
                p_resp = client.get(product_url)
                p_resp.raise_for_status()
            except Exception as exc:
                logger.warning("Product fetch failed (%s): %s", product_url, exc)
                continue

            parsed = _parse_product_page(p_resp.text, product_url, site.product_selectors)
            if not parsed:
                continue

            products.append(
                {
                    "name": parsed.name,
                    "price": parsed.price or 0,
                    "image": parsed.image,
                    "store": site.name,
                    "url": parsed.url,
                    "location": "",
                }
            )

        logger.info("Extracted %s products from %s", len(products), site.name)

    return products

