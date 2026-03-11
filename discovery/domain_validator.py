from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

import tldextract
from bs4 import BeautifulSoup

from network.http_client import AsyncHttpClient
from utils.logger import get_logger


logger = get_logger("discovery.domain_validator")

_ECOM_KEYWORDS = (
    "add to cart",
    "buy now",
    "checkout",
    "shopping cart",
    "cart",
    "order now",
    "in stock",
)

_PRICE_RE = re.compile(r"\b\d{2,3}(?:,\d{3})*(?:\.\d{2})?\b")
_CURRENCY_RE = re.compile(r"(PKR|Rs\.?|Rupees|\u20A8)", re.IGNORECASE)

_extract = tldextract.TLDExtract(suffix_list_urls=None)


@dataclass
class DomainValidationResult:
    domain: str
    url: str
    is_valid: bool
    reason: str
    signals: dict[str, bool]


def normalize_domain(value: str) -> str:
    if not value:
        return ""
    if "://" not in value:
        value = f"http://{value}"
    parsed = urlparse(value)
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def is_pk_domain(domain: str) -> bool:
    if not domain:
        return False
    result = _extract(domain)
    return result.suffix.endswith("pk")


def _extract_signals(html: str) -> dict[str, bool]:
    soup = BeautifulSoup(html, "lxml")
    text = " ".join(soup.get_text(" ", strip=True).lower().split())
    has_keywords = any(word in text for word in _ECOM_KEYWORDS)
    has_currency = bool(_CURRENCY_RE.search(text))
    has_price = bool(_PRICE_RE.search(text)) and has_currency
    has_schema = False
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        if script.string and "Product" in script.string:
            has_schema = True
            break
    return {
        "has_keywords": has_keywords,
        "has_currency": has_currency,
        "has_price": has_price,
        "has_schema": has_schema,
    }


class DomainValidator:
    def __init__(self, client: AsyncHttpClient) -> None:
        self.client = client

    async def validate(self, domain: str) -> DomainValidationResult:
        normalized = normalize_domain(domain)
        if not normalized:
            return DomainValidationResult(domain=domain, url="", is_valid=False, reason="empty", signals={})

        pk_domain = is_pk_domain(normalized)

        for scheme in ("https", "http"):
            url = f"{scheme}://{normalized}"
            try:
                result = await self.client.fetch(url, allow_statuses=(403, 401))
                signals = _extract_signals(result.text)
                if not pk_domain and not signals.get("has_currency"):
                    return DomainValidationResult(
                        domain=normalized,
                        url=result.final_url or url,
                        is_valid=False,
                        reason="non_pk_no_pkr",
                        signals=signals,
                    )
                if any(signals.values()):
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
                    reason="no_ecommerce_signals",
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
