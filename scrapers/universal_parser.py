from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable
from urllib.parse import urlparse

from bs4 import BeautifulSoup


_PRICE_RE = re.compile(r"(\d{1,3}(?:[.,]\d{3})+|\d+)(?:[.,]\d{2})?")
_CURRENCY_RE = re.compile(r"(PKR|Rs\.?|Rupees|\u20A8)", re.IGNORECASE)

_PHONE_RE = re.compile(r"(?:\+92|0092|0)\s?\d{2,3}[\s-]?\d{7}")

_CITY_NAMES = [
    "karachi",
    "lahore",
    "islamabad",
    "rawalpindi",
    "faisalabad",
    "multan",
    "peshawar",
    "quetta",
    "sialkot",
    "gujranwala",
    "hyderabad",
    "sargodha",
    "bahawalpur",
    "abbottabad",
    "sukkur",
    "larkana",
    "rahim yar khan",
    "gujrat",
    "mansehra",
    "mardan",
    "okara",
]

_ADDRESS_HINTS = (
    "street",
    "st.",
    "road",
    "rd.",
    "avenue",
    "block",
    "sector",
    "phase",
    "dha",
    "gulshan",
    "model town",
    "bahria",
    "cantt",
    "mall",
)


@dataclass
class ParsedProduct:
    name: str
    price: float | None
    currency: str
    image: str
    store: str
    category: str
    url: str
    city: str
    address: str
    phone: str


def _extract_text(node) -> str:
    if not node:
        return ""
    return " ".join(str(node.get_text(" ", strip=True)).split())


def _extract_first_text(soup: BeautifulSoup, selectors: Iterable[str]) -> str:
    for selector in selectors:
        node = soup.select_one(selector)
        if node:
            text = _extract_text(node)
            if text:
                return text
    return ""


def _extract_first_attr(soup: BeautifulSoup, selectors: Iterable[str], attr: str) -> str:
    for selector in selectors:
        node = soup.select_one(selector)
        if node and node.get(attr):
            return str(node.get(attr)).strip()
    return ""


def _normalize_price(value: str) -> float | None:
    if not value:
        return None
    match = _PRICE_RE.search(value)
    if not match:
        return None
    raw = match.group(0)
    cleaned = raw.replace(",", "")
    try:
        amount = float(cleaned)
        return amount if amount > 0 else None
    except ValueError:
        return None


def _detect_currency(text: str) -> str:
    if _CURRENCY_RE.search(text):
        return "PKR"
    return ""


def _extract_category(soup: BeautifulSoup) -> str:
    breadcrumb = soup.select_one("nav.breadcrumb") or soup.select_one(".breadcrumb")
    if breadcrumb:
        text = _extract_text(breadcrumb)
        if text:
            return text
    meta = soup.select_one("meta[property='product:category']")
    if meta and meta.get("content"):
        return str(meta.get("content")).strip()
    return ""


def _extract_location_info(html: str) -> tuple[str, str, str]:
    soup = BeautifulSoup(html, "lxml")
    candidates: list[str] = []
    for selector in ("address", "#contact", ".contact", "#footer", ".footer"):
        node = soup.select_one(selector)
        if node:
            candidates.append(_extract_text(node))
    if not candidates:
        candidates.append(_extract_text(soup.body)[:1000])
    text = " ".join(candidates)
    phones = ", ".join(sorted(set(m.group(0) for m in _PHONE_RE.finditer(text))))

    address = ""
    lowered = text.lower()
    if any(hint in lowered for hint in _ADDRESS_HINTS):
        address = text[:300]

    city = ""
    for name in _CITY_NAMES:
        if name in lowered:
            city = name.title()
            break

    return address.strip(), city, phones


def parse_product(html: str, url: str, store: str) -> ParsedProduct | None:
    soup = BeautifulSoup(html, "lxml")

    name = _extract_first_text(
        soup,
        [
            "h1",
            ".product-title",
            ".product-name",
            "meta[property='og:title']",
        ],
    )
    if not name:
        return None

    price_text = _extract_first_text(
        soup,
        [
            ".price",
            ".product-price",
            ".amount",
            "[data-price]",
            "meta[property='product:price:amount']",
        ],
    )
    if not price_text:
        price_text = _extract_first_attr(soup, ["meta[property='product:price:amount']"], "content")

    price = _normalize_price(price_text)
    currency = _detect_currency(price_text or html)
    if not currency:
        currency = "PKR"

    image = _extract_first_attr(
        soup,
        ["meta[property='og:image']", ".product img", ".product-image img", "img"],
        "content",
    )
    if not image:
        image = _extract_first_attr(
            soup,
            ["meta[property='og:image']", ".product img", ".product-image img", "img"],
            "src",
        )

    category = _extract_category(soup)
    address, city, phone = _extract_location_info(html)

    parsed = urlparse(url)
    store_name = store or parsed.netloc

    return ParsedProduct(
        name=name,
        price=price,
        currency=currency,
        image=image,
        store=store_name,
        category=category,
        url=url,
        city=city,
        address=address,
        phone=phone,
    )
