from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Iterable, Any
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
    soup = BeautifulSoup(html or "", "lxml")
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


def _clean_title(text: str) -> str:
    if not text:
        return ""
    cleaned = " ".join(text.split())
    cleaned = re.split(r"\s[|\\-–]\s", cleaned, maxsplit=1)[0]
    cleaned = re.sub(r"\\bprice in pakistan.*$", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned


def _iter_jsonld_nodes(data: Any) -> Iterable[dict]:
    if isinstance(data, dict):
        yield data
        for value in data.values():
            yield from _iter_jsonld_nodes(value)
    elif isinstance(data, list):
        for item in data:
            yield from _iter_jsonld_nodes(item)


def _coerce_price(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        numeric = float(value)
        return numeric if numeric > 0 else None
    text = str(value).strip()
    if not text:
        return None
    return _normalize_price(text)


def _extract_jsonld_price(soup: BeautifulSoup) -> tuple[float | None, str | None]:
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text(" ", strip=True)
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except Exception:
            continue

        for node in _iter_jsonld_nodes(payload):
            if not isinstance(node, dict):
                continue
            node_type = str(node.get("@type") or "").lower()
            offers = node.get("offers")
            if offers is not None:
                offers_list = offers if isinstance(offers, list) else [offers]
                for offer in offers_list:
                    if not isinstance(offer, dict):
                        continue
                    price = _coerce_price(offer.get("price"))
                    if price is not None:
                        currency = offer.get("priceCurrency") or offer.get("price_currency")
                        return price, str(currency) if currency else None
                    price_spec = offer.get("priceSpecification")
                    if isinstance(price_spec, dict):
                        price = _coerce_price(price_spec.get("price"))
                        if price is not None:
                            currency = price_spec.get("priceCurrency")
                            return price, str(currency) if currency else None
            if node_type in {"product", "offer"}:
                price = _coerce_price(node.get("price"))
                if price is not None:
                    currency = node.get("priceCurrency") or node.get("price_currency")
                    return price, str(currency) if currency else None
                price_spec = node.get("priceSpecification")
                if isinstance(price_spec, dict):
                    price = _coerce_price(price_spec.get("price"))
                    if price is not None:
                        currency = price_spec.get("priceCurrency")
                        return price, str(currency) if currency else None

    return None, None


def _extract_jsonld_name(soup: BeautifulSoup) -> str:
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text(" ", strip=True)
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except Exception:
            continue
        for node in _iter_jsonld_nodes(payload):
            if not isinstance(node, dict):
                continue
            node_type = str(node.get("@type") or "").lower()
            if node_type == "product" and node.get("name"):
                return str(node.get("name")).strip()
    return ""


def parse_product(html: str, url: str, store: str) -> ParsedProduct | None:
    soup = BeautifulSoup(html or "", "lxml")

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
        name = _extract_first_attr(
            soup,
            [
                "meta[property='og:title']",
                "meta[name='twitter:title']",
                "meta[name='title']",
            ],
            "content",
        )
    if not name and soup.title and soup.title.string:
        name = _clean_title(soup.title.string.strip())
    if not name:
        name = _extract_jsonld_name(soup)
    if not name:
        return None

    price_text = _extract_first_text(
        soup,
        [
            ".price",
            ".product-price",
            ".amount",
            "meta[itemprop='price']",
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

    if price is None:
        jsonld_price, jsonld_currency = _extract_jsonld_price(soup)
        if jsonld_price is not None:
            price = jsonld_price
            if jsonld_currency:
                currency = jsonld_currency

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
