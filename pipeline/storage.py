from __future__ import annotations

import asyncio
import hashlib
import json
import os
from typing import Any
from urllib.parse import urlparse

from pipeline.database import create_postgres_tables
from services.product_match_service import compute_product_identity
from utils.logger import get_logger
from dotenv import load_dotenv


logger = get_logger("pipeline.storage")


class StorageBackend:
    async def init(self) -> None:
        return None

    async def save_product(self, product: dict[str, Any]) -> None:
        raise NotImplementedError

    async def save_domain(self, domain: dict[str, Any]) -> None:
        raise NotImplementedError

    async def close(self) -> None:
        return None


class JsonStorage(StorageBackend):
    def __init__(self, base_dir: str = "data") -> None:
        self.base_dir = base_dir
        self.products_path = os.path.join(base_dir, "products.jsonl")
        self.domains_path = os.path.join(base_dir, "domains.jsonl")
        self._lock = asyncio.Lock()

    async def init(self) -> None:
        os.makedirs(self.base_dir, exist_ok=True)

    async def _append(self, path: str, payload: dict[str, Any]) -> None:
        line = json.dumps(payload, ensure_ascii=True)
        async with self._lock:
            await asyncio.to_thread(self._write_line, path, line)

    @staticmethod
    def _write_line(path: str, line: str) -> None:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    async def save_product(self, product: dict[str, Any]) -> None:
        await self._append(self.products_path, _normalize_product_payload(product))

    async def save_domain(self, domain: dict[str, Any]) -> None:
        await self._append(self.domains_path, domain)


class PostgresStorage(StorageBackend):
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        self._pool = None

    async def init(self) -> None:
        load_dotenv(override=False)
        import asyncpg  # type: ignore

        self._pool = await asyncpg.create_pool(self.dsn, min_size=1, max_size=5)
        async with self._pool.acquire() as conn:
            await create_postgres_tables(conn)
            await _ensure_min_products_table(conn)

    async def save_product(self, product: dict[str, Any]) -> None:
        if not self._pool:
            return
        payload = _normalize_product_payload(product)
        query = """
        INSERT INTO products (
            domain,
            product_id,
            product_name,
            brand,
            model,
            store_id,
            store_name,
            store_domain,
            product,
            store,
            price,
            currency,
            product_url,
            url,
            category,
            image,
            image_url,
            city,
            address,
            phone,
            crawled_at,
            scraped_at
        )
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20, NOW(), NOW())
        ON CONFLICT (product_url) DO UPDATE
        SET domain = EXCLUDED.domain,
            product_id = EXCLUDED.product_id,
            product_name = EXCLUDED.product_name,
            brand = EXCLUDED.brand,
            model = EXCLUDED.model,
            store_id = EXCLUDED.store_id,
            store_name = EXCLUDED.store_name,
            store_domain = EXCLUDED.store_domain,
            product = EXCLUDED.product,
            store = EXCLUDED.store,
            price = EXCLUDED.price,
            currency = EXCLUDED.currency,
            category = EXCLUDED.category,
            image = EXCLUDED.image,
            image_url = EXCLUDED.image_url,
            city = EXCLUDED.city,
            address = EXCLUDED.address,
            phone = EXCLUDED.phone,
            crawled_at = NOW(),
            scraped_at = NOW();
        """
        async with self._pool.acquire() as conn:
            await conn.execute(
                query,
                payload.get("domain"),
                payload.get("product_id"),
                payload.get("product_name"),
                payload.get("brand"),
                payload.get("model"),
                payload.get("store_id"),
                payload.get("store_name"),
                payload.get("store_domain"),
                payload.get("product_name"),
                payload.get("store_name"),
                payload.get("price"),
                payload.get("currency"),
                payload.get("product_url"),
                payload.get("product_url"),
                payload.get("category"),
                payload.get("image"),
                payload.get("image_url"),
                payload.get("city"),
                payload.get("address"),
                payload.get("phone"),
            )
            if payload.get("product_id") and payload.get("store_id") and payload.get("price") is not None:
                await conn.execute(
                    """
                    INSERT INTO price_history (product_id, store_id, price, recorded_at)
                    VALUES ($1, $2, $3, NOW())
                    """,
                    payload.get("product_id"),
                    payload.get("store_id"),
                    payload.get("price"),
                )

    async def save_domain(self, domain: dict[str, Any]) -> None:
        if not self._pool:
            return
        domain_value = _safe_text(domain.get("domain"))
        if not domain_value:
            return
        source_value = _safe_text(domain.get("source")) or "unknown"
        signals_json = json.dumps(domain.get("signals", {}) or {})
        query = """
        INSERT INTO domains (domain, source, signals, discovered_at, last_seen)
        VALUES ($1,$2,$3::jsonb, NOW(), NOW())
        ON CONFLICT (domain) DO UPDATE
        SET last_seen = NOW(),
            signals = EXCLUDED.signals;
        """
        async with self._pool.acquire() as conn:
            await conn.execute(query, domain_value, source_value, signals_json)

    async def close(self) -> None:
        if self._pool:
            await self._pool.close()
            self._pool = None


class MongoStorage(StorageBackend):
    def __init__(self, uri: str, db_name: str, products_collection: str, domains_collection: str) -> None:
        self.uri = uri
        self.db_name = db_name
        self.products_collection = products_collection
        self.domains_collection = domains_collection
        self._client = None
        self._db = None

    async def init(self) -> None:
        from motor.motor_asyncio import AsyncIOMotorClient  # type: ignore

        self._client = AsyncIOMotorClient(self.uri)
        self._db = self._client[self.db_name]

    async def save_product(self, product: dict[str, Any]) -> None:
        if not self._db:
            return
        payload = _normalize_product_payload(product)
        await self._db[self.products_collection].update_one(
            {"product_url": payload.get("product_url")},
            {"$set": payload},
            upsert=True,
        )

    async def save_domain(self, domain: dict[str, Any]) -> None:
        if not self._db:
            return
        await self._db[self.domains_collection].update_one(
            {"domain": domain.get("domain")},
            {"$set": domain},
            upsert=True,
        )

    async def close(self) -> None:
        if self._client:
            self._client.close()
            self._client = None
            self._db = None


def build_storage() -> StorageBackend:
    load_dotenv(override=False)
    backend = os.getenv("STORAGE_BACKEND", "postgres").lower()
    if backend == "postgres":
        dsn = os.getenv("POSTGRES_DSN", "")
        if not dsn:
            raise RuntimeError("POSTGRES_DSN is required for postgres storage")
        return PostgresStorage(dsn)
    if backend == "mongo":
        uri = os.getenv("MONGO_URI", "")
        if not uri:
            raise RuntimeError("MONGO_URI is required for mongo storage")
        return MongoStorage(
            uri=uri,
            db_name=os.getenv("MONGO_DB", "price_intelligence"),
            products_collection=os.getenv("MONGO_PRODUCTS_COLLECTION", "products"),
            domains_collection=os.getenv("MONGO_DOMAINS_COLLECTION", "domains"),
        )
    return JsonStorage(base_dir=os.getenv("JSON_OUTPUT_DIR", "data"))


def _safe_text(value: Any) -> str:
    return str(value or "").strip()


def _extract_domain(product_url: str, store_name: str) -> str:
    parsed = urlparse(product_url or "")
    if parsed.netloc:
        return parsed.netloc.lower()
    candidate = store_name.strip().lower()
    if "." in candidate and " " not in candidate:
        return candidate
    return ""


def _store_id(store_name: str, store_domain: str) -> str:
    base = (store_domain or store_name or "unknown").strip().lower()
    digest = hashlib.sha1(base.encode("utf-8")).hexdigest()[:12]
    return f"{base.replace(' ', '_')[:32] or 'store'}_{digest}"


def _normalize_product_payload(product: dict[str, Any]) -> dict[str, Any]:
    name = _safe_text(product.get("product_name") or product.get("name") or product.get("product"))
    store_name = _safe_text(product.get("store_name") or product.get("store"))
    product_url = _safe_text(product.get("product_url") or product.get("url") or product.get("source_url"))

    identity = compute_product_identity(name) if name else {
        "product_id": None,
        "brand": None,
        "model": None,
        "storage_gb": None,
        "normalized_name": "",
    }

    store_domain = _safe_text(product.get("store_domain")) or _extract_domain(product_url, store_name)
    store_id = _safe_text(product.get("store_id")) or _store_id(store_name, store_domain)
    if not product_url and name:
        fallback_key = hashlib.sha1(f"{store_id}|{name}".encode("utf-8")).hexdigest()[:16]
        product_url = f"urn:product:{fallback_key}"

    return {
        "domain": _safe_text(product.get("domain")) or store_domain or _extract_domain(product_url, store_name),
        "product_id": _safe_text(product.get("product_id") or identity.get("product_id")) or None,
        "product_name": name,
        "brand": _safe_text(product.get("brand") or identity.get("brand")) or None,
        "model": _safe_text(product.get("model") or identity.get("model")) or None,
        "store_id": store_id,
        "store_name": store_name,
        "store_domain": store_domain,
        "price": product.get("price"),
        "currency": _safe_text(product.get("currency") or "PKR") or "PKR",
        "product_url": product_url,
        "category": _safe_text(product.get("category")),
        "image": _safe_text(product.get("image")),
        "image_url": _safe_text(product.get("image_url") or product.get("image")),
        "city": _safe_text(product.get("city")),
        "address": _safe_text(product.get("address")),
        "phone": _safe_text(product.get("phone")),
    }


async def _ensure_min_products_table(conn) -> None:
    exists = await conn.fetchval("SELECT to_regclass('public.products')")
    if exists:
        return
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS products (
            id SERIAL PRIMARY KEY,
            domain TEXT,
            product_name TEXT,
            product_url TEXT,
            price NUMERIC,
            currency TEXT,
            image_url TEXT,
            scraped_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
