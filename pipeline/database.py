from __future__ import annotations

PRODUCTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS products (
    id BIGSERIAL PRIMARY KEY,
    store_domain TEXT,
    name TEXT,
    price NUMERIC,
    currency TEXT,
    url TEXT UNIQUE,
    category TEXT,
    image TEXT,
    city TEXT,
    address TEXT,
    phone TEXT,
    crawled_at TIMESTAMPTZ DEFAULT NOW()
);
"""

DOMAINS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS domains (
    id BIGSERIAL PRIMARY KEY,
    domain TEXT UNIQUE,
    source TEXT,
    signals JSONB,
    first_seen TIMESTAMPTZ DEFAULT NOW(),
    last_seen TIMESTAMPTZ DEFAULT NOW()
);
"""


async def create_postgres_tables(conn) -> None:
    await conn.execute(PRODUCTS_TABLE_SQL)
    await conn.execute(DOMAINS_TABLE_SQL)
