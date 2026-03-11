from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from pipeline.database import create_postgres_tables
from utils.logger import get_logger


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
        await self._append(self.products_path, product)

    async def save_domain(self, domain: dict[str, Any]) -> None:
        await self._append(self.domains_path, domain)


class PostgresStorage(StorageBackend):
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        self._pool = None

    async def init(self) -> None:
        import asyncpg  # type: ignore

        self._pool = await asyncpg.create_pool(self.dsn, min_size=1, max_size=5)
        async with self._pool.acquire() as conn:
            await create_postgres_tables(conn)

    async def save_product(self, product: dict[str, Any]) -> None:
        if not self._pool:
            return
        query = """
        INSERT INTO products (store_domain, name, price, currency, url, category, image, city, address, phone)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
        ON CONFLICT (url) DO UPDATE
        SET price = EXCLUDED.price,
            currency = EXCLUDED.currency,
            category = EXCLUDED.category,
            image = EXCLUDED.image,
            city = EXCLUDED.city,
            address = EXCLUDED.address,
            phone = EXCLUDED.phone,
            crawled_at = NOW();
        """
        async with self._pool.acquire() as conn:
            await conn.execute(
                query,
                product.get("store"),
                product.get("name"),
                product.get("price"),
                product.get("currency"),
                product.get("url"),
                product.get("category"),
                product.get("image"),
                product.get("city"),
                product.get("address"),
                product.get("phone"),
            )

    async def save_domain(self, domain: dict[str, Any]) -> None:
        if not self._pool:
            return
        query = """
        INSERT INTO domains (domain, source, signals)
        VALUES ($1,$2,$3)
        ON CONFLICT (domain) DO UPDATE
        SET last_seen = NOW(),
            signals = EXCLUDED.signals;
        """
        async with self._pool.acquire() as conn:
            await conn.execute(query, domain.get("domain"), domain.get("source"), domain.get("signals", {}))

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
        await self._db[self.products_collection].update_one(
            {"url": product.get("url")},
            {"$set": product},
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
    backend = os.getenv("STORAGE_BACKEND", "json").lower()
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
