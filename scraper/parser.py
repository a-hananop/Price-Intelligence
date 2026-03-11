from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from bs4 import BeautifulSoup


_PRICE_RE = re.compile(r"\d+(?:\.\d+)?")


def extract_text(node, default: str = "") -> str:
    if not node:
        return default
    return " ".join(str(node.get_text(" ", strip=True)).split())


def extract_first_text(soup: BeautifulSoup, selectors: Iterable[str]) -> str:
    for selector in selectors:
        node = soup.select_one(selector)
        if node:
            return extract_text(node)
    return ""


def extract_first_attr(soup: BeautifulSoup, selectors: Iterable[str], attr: str) -> str:
    for selector in selectors:
        node = soup.select_one(selector)
        if node and node.get(attr):
            return str(node.get(attr)).strip()
    return ""


def parse_price(value: str) -> float | None:
    if not value:
        return None
    cleaned = value.replace(",", "")
    match = _PRICE_RE.search(cleaned)
    if not match:
        return None
    try:
        amount = float(match.group())
        return amount if amount > 0 else None
    except ValueError:
        return None


@dataclass
class ParsedProduct:
    name: str
    price: float | None
    image: str
    url: str

