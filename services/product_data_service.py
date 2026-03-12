from __future__ import annotations

import json
import os
import re
import threading
import time
from typing import Any

from utils.logger import get_logger
from services.product_match_service import compute_product_identity
from dotenv import load_dotenv


logger = get_logger("services.product_data")

_CACHE_LOCK = threading.Lock()
_CACHE_TTL_SECONDS = int(os.getenv("PRODUCT_DATA_CACHE_TTL_SECONDS", "120"))
_MAX_READ = int(os.getenv("PRODUCT_DATA_MAX_READ", "5000"))
_CACHE: dict[str, Any] = {"expires": 0.0, "items": []}
_REQUIRE_PRICE = os.getenv("PRODUCTS_REQUIRE_PRICE", "true").strip().lower() in {"1", "true", "yes", "on"}
_MIN_PRICE = float(os.getenv("PRODUCTS_MIN_PRICE", "0") or 0)


def fetch_products(
    *,
    category: str | None = "electronics",
    query: str | None = None,
    limit: int = 200,
    verbose: bool = True,
) -> list[dict]:
    items = _get_cached_products(verbose=verbose)
    filtered = _filter_products(items, category=category, query=query)
    if limit > 0:
        filtered = filtered[:limit]
    return filtered


def refresh_cache() -> None:
    with _CACHE_LOCK:
        _CACHE["expires"] = 0.0
        _CACHE["items"] = []


def _get_cached_products(*, verbose: bool = True) -> list[dict]:
    now = time.time()
    with _CACHE_LOCK:
        if _CACHE["expires"] > now and _CACHE["items"]:
            return list(_CACHE["items"])

    items = _load_products(verbose=verbose)
    with _CACHE_LOCK:
        _CACHE["expires"] = now + _CACHE_TTL_SECONDS
        _CACHE["items"] = list(items)
    return items


def _load_products(*, verbose: bool = True) -> list[dict]:
    load_dotenv(override=False)
    backend = os.getenv("STORAGE_BACKEND", "postgres").lower()
    items: list[dict] = []

    if backend == "postgres":
        items = _load_from_postgres(limit=_MAX_READ)
    elif backend == "mongo":
        items = _load_from_mongo(limit=_MAX_READ)
    else:
        items = _load_from_jsonl(limit=_MAX_READ)

    normalized = [_normalize_product(item) for item in items if item]
    if verbose:
        logger.info("Loaded %s products from %s", len(normalized), backend)
    return normalized


def _load_from_jsonl(*, limit: int) -> list[dict]:
    base_dir = os.getenv("JSON_OUTPUT_DIR", "data")
    path = os.path.join(base_dir, "products.jsonl")
    if not os.path.exists(path):
        return []

    items: list[dict] = []
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            if limit and len(items) >= limit:
                break
            line = line.strip()
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return items


def _load_from_postgres(*, limit: int) -> list[dict]:
    load_dotenv(override=False)
    dsn = os.getenv("POSTGRES_DSN", "")
    if not dsn:
        logger.warning("POSTGRES_DSN is not set")
        return []

    conn = None
    try:
        import psycopg2  # type: ignore
        conn = psycopg2.connect(dsn)

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    product_id,
                    COALESCE(product_name, product) AS product_name,
                    brand,
                    model,
                    store_id,
                    COALESCE(store_name, store) AS store_name,
                    store_domain,
                    price,
                    currency,
                    COALESCE(product_url, url) AS product_url,
                    category,
                    image,
                    city,
                    address,
                    phone,
                    crawled_at
                FROM products
                ORDER BY crawled_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            rows = cur.fetchall()
        return [
            {
                "product_id": row[0],
                "product_name": row[1],
                "brand": row[2],
                "model": row[3],
                "store_id": row[4],
                "store_name": row[5],
                "store_domain": row[6],
                "price": row[7],
                "currency": row[8],
                "product_url": row[9],
                "category": row[10],
                "image": row[11],
                "city": row[12],
                "address": row[13],
                "phone": row[14],
                "timestamp": row[15],
            }
            for row in rows
        ]
    except Exception as exc:
        logger.warning("Postgres load failed: %s", exc)
        return []
    finally:
        if conn:
            conn.close()


def _load_from_mongo(*, limit: int) -> list[dict]:
    uri = os.getenv("MONGO_URI", "")
    if not uri:
        return []
    try:
        from pymongo import MongoClient  # type: ignore
    except Exception as exc:
        logger.warning("Mongo client not available: %s", exc)
        return []

    db_name = os.getenv("MONGO_DB", "price_intelligence")
    collection = os.getenv("MONGO_PRODUCTS_COLLECTION", "products")
    client = MongoClient(uri)
    try:
        cursor = client[db_name][collection].find({}, limit=limit).sort("crawled_at", -1)
        return list(cursor)
    except Exception as exc:
        logger.warning("Mongo load failed: %s", exc)
        return []
    finally:
        client.close()


def _normalize_product(raw: dict) -> dict:
    name = str(raw.get("product_name") or raw.get("product") or raw.get("name") or "").strip()
    price = _safe_float(raw.get("price"))
    store = str(raw.get("source_store") or raw.get("store_name") or raw.get("store") or "").strip()
    url = str(raw.get("product_url") or raw.get("source_url") or raw.get("url") or "").strip()
    category = str(raw.get("category") or "").strip()

    identity = compute_product_identity(name) if name else {}

    return {
        "product_id": raw.get("product_id") or identity.get("product_id"),
        "product": name,
        "name": name,
        "product_name": name,
        "price": price,
        "currency": raw.get("currency") or "PKR",
        "category": category,
        "rating": raw.get("rating") or 0,
        "reviews": raw.get("reviews") or 0,
        "in_stock": raw.get("in_stock", True),
        "source_store": store,
        "store": store,
        "store_name": store,
        "store_id": raw.get("store_id"),
        "store_domain": raw.get("store_domain"),
        "source_url": url,
        "url": url,
        "product_url": url,
        "brand": raw.get("brand") or identity.get("brand"),
        "model": raw.get("model") or identity.get("model"),
        "image": raw.get("image") or "",
        "city": raw.get("city") or "",
        "address": raw.get("address") or "",
        "phone": raw.get("phone") or "",
        "timestamp": raw.get("timestamp") or raw.get("crawled_at"),
    }


def search_products(
    query: str,
    *,
    limit: int = 50,
) -> list[dict]:
    """
    Fast product search. Uses PostgreSQL LIKE matching when available,
    otherwise falls back to cached filtering.
    Returns minimal fields: product_name, price, currency, product_url.
    """
    if not query:
        return []
    backend = os.getenv("STORAGE_BACKEND", "postgres").lower()
    if backend != "postgres":
        items = fetch_products(category="electronics", query=query, limit=limit, verbose=False)
        return [
            {
                "product_id": item.get("product_id"),
                "product_name": item.get("product") or item.get("name"),
                "best_price": item.get("price"),
                "store": item.get("store") or item.get("store_name"),
                "product_url": item.get("url") or item.get("product_url"),
                "price": item.get("price"),
                "currency": item.get("currency") or "PKR",
                "product": item.get("product") or item.get("name"),
                "url": item.get("url") or item.get("product_url"),
            }
            for item in items
        ]

    limit = max(1, min(limit, 200))
    dsn = os.getenv("POSTGRES_DSN", "")
    if not dsn:
        return []

    conn = None
    try:
        import psycopg2  # type: ignore
        conn = psycopg2.connect(dsn)

        with conn.cursor() as cur:
            if _REQUIRE_PRICE:
                cur.execute(
                    """
                    SELECT *
                    FROM products
                    WHERE LOWER(COALESCE(product_name, product, '')) LIKE LOWER(%s)
                      AND price IS NOT NULL
                      AND price > %s
                    LIMIT %s
                    """,
                    (f"%{query}%", _MIN_PRICE, limit),
                )
            else:
                cur.execute(
                    """
                    SELECT *
                    FROM products
                    WHERE LOWER(COALESCE(product_name, product, '')) LIKE LOWER(%s)
                    LIMIT %s
                    """,
                    (f"%{query}%", limit),
                )
            rows = cur.fetchall()
            columns = [desc[0] for desc in cur.description]
        results = []
        for row in rows:
            item = dict(zip(columns, row))
            item["best_price"] = item.get("price")
            item["store"] = item.get("domain")
            item["product"] = item.get("product_name")
            item["url"] = item.get("product_url")
            results.append(item)
        return results
    except Exception as exc:
        logger.warning("Postgres search failed: %s", exc)
        return []
    finally:
        if conn:
            conn.close()


def suggest_products(
    query: str | None,
    *,
    limit: int = 8,
) -> list[str]:
    """
    Return product-name suggestions strictly from available DB products.
    """
    backend = os.getenv("STORAGE_BACKEND", "postgres").lower()
    limit = max(1, min(int(limit or 8), 20))

    if backend != "postgres":
        items = fetch_products(category="electronics", query=None, limit=300, verbose=False)
        cleaned: list[str] = []
        seen: set[str] = set()
        q = (query or "").strip().lower()
        for item in items:
            name = str(item.get("product") or item.get("name") or "").strip()
            if not name:
                continue
            if q and q not in name.lower():
                continue
            key = name.lower()
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(name)
            if len(cleaned) >= limit:
                break
        return cleaned

    dsn = os.getenv("POSTGRES_DSN", "")
    if not dsn:
        return []

    query_text = str(query or "").strip()
    like = f"%{query_text}%"

    conn = None
    try:
        import psycopg2  # type: ignore
        conn = psycopg2.connect(dsn)
        with conn.cursor() as cur:
            if query_text:
                if _REQUIRE_PRICE:
                    cur.execute(
                        """
                        SELECT DISTINCT ON (LOWER(COALESCE(product_name, product, '')))
                            COALESCE(product_name, product, '')
                        FROM products
                        WHERE COALESCE(product_name, product, '') <> ''
                          AND LOWER(COALESCE(product_name, product, '')) LIKE LOWER(%s)
                          AND price IS NOT NULL
                          AND price > %s
                        ORDER BY LOWER(COALESCE(product_name, product, '')) ASC, crawled_at DESC
                        LIMIT %s
                        """,
                        (like, _MIN_PRICE, limit),
                    )
                else:
                    cur.execute(
                        """
                        SELECT DISTINCT ON (LOWER(COALESCE(product_name, product, '')))
                            COALESCE(product_name, product, '')
                        FROM products
                        WHERE COALESCE(product_name, product, '') <> ''
                          AND LOWER(COALESCE(product_name, product, '')) LIKE LOWER(%s)
                        ORDER BY LOWER(COALESCE(product_name, product, '')) ASC, crawled_at DESC
                        LIMIT %s
                        """,
                        (like, limit),
                    )
            else:
                if _REQUIRE_PRICE:
                    cur.execute(
                        """
                        SELECT DISTINCT ON (LOWER(COALESCE(product_name, product, '')))
                            COALESCE(product_name, product, '')
                        FROM products
                        WHERE COALESCE(product_name, product, '') <> ''
                          AND price IS NOT NULL
                          AND price > %s
                        ORDER BY crawled_at DESC
                        LIMIT %s
                        """,
                        (_MIN_PRICE, limit),
                    )
                else:
                    cur.execute(
                        """
                        SELECT DISTINCT ON (LOWER(COALESCE(product_name, product, '')))
                            COALESCE(product_name, product, '')
                        FROM products
                        WHERE COALESCE(product_name, product, '') <> ''
                        ORDER BY crawled_at DESC
                        LIMIT %s
                        """,
                        (limit,),
                    )
            rows = cur.fetchall()
        return [str(row[0]).strip() for row in rows if row and str(row[0]).strip()]
    except Exception as exc:
        logger.warning("Postgres suggestion failed: %s", exc)
        return []
    finally:
        if conn:
            conn.close()


def _safe_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _filter_products(
    items: list[dict],
    *,
    category: str | None,
    query: str | None,
) -> list[dict]:
    filtered = items

    if category:
        cat = category.strip().lower()
        if cat and cat != "electronics":
            filtered = [
                item for item in filtered
                if _category_match(item, cat)
            ]

    if query:
        q = _normalize_query(query)
        if q:
            filtered = [item for item in filtered if _query_match(item, q)]

    if _REQUIRE_PRICE:
        filtered = [
            item for item in filtered
            if (item.get("price") is not None and _safe_float(item.get("price")) is not None and _safe_float(item.get("price")) > _MIN_PRICE)
        ]

    return filtered


def _category_match(item: dict, category: str) -> bool:
    item_category = str(item.get("category") or "").strip().lower()
    if item_category and category in item_category:
        return True
    name = str(item.get("product") or item.get("name") or "").lower()
    return category in name


def _normalize_query(query: str) -> str:
    text = (query or "").strip().lower()
    return re.sub(r"\s+", " ", text)


def _query_match(item: dict, query: str) -> bool:
    name = str(item.get("product") or item.get("name") or "").lower()
    if not name:
        return False
    tokens = [t for t in re.split(r"\s+", query) if len(t) > 1]
    return all(token in name for token in tokens)
