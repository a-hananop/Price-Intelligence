"""
scrapers/__init__.py
Compatibility wrapper that delegates to the crawler storage reader.
"""
from __future__ import annotations

import os

from services.product_data_service import fetch_products


def fetch_category(
    category: str = "electronics",
    max_pages: int = 2,
    query: str | None = None,
    verbose: bool = True,
) -> list[dict]:
    per_page = int(os.getenv("PRODUCTS_PER_PAGE", "200"))
    limit = max(1, max_pages) * per_page
    return fetch_products(category=category, query=query, limit=limit, verbose=verbose)
