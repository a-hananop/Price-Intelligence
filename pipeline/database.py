from __future__ import annotations

PRODUCTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS products (
    id BIGSERIAL PRIMARY KEY,
    domain TEXT,
    product_id TEXT,
    product_name TEXT,
    brand TEXT,
    model TEXT,
    store_id TEXT,
    store_name TEXT,
    store_domain TEXT,
    product TEXT,
    store TEXT,
    price NUMERIC,
    currency TEXT,
    product_url TEXT UNIQUE,
    url TEXT,
    category TEXT,
    image TEXT,
    image_url TEXT,
    city TEXT,
    address TEXT,
    phone TEXT,
    crawled_at TIMESTAMPTZ DEFAULT NOW(),
    scraped_at TIMESTAMPTZ DEFAULT NOW()
);
"""

PRODUCTS_ALTER_SQL = [
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS domain TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS product_id TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS product_name TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS brand TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS model TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS store_id TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS store_name TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS store_domain TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS product TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS store TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS price NUMERIC;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS currency TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS product_url TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS url TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS category TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS image TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS image_url TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS city TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS address TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS phone TEXT;",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS crawled_at TIMESTAMPTZ DEFAULT NOW();",
    "ALTER TABLE products ADD COLUMN IF NOT EXISTS scraped_at TIMESTAMPTZ DEFAULT NOW();",
]

PRODUCTS_INDEX_SQL = [
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_products_product_url ON products (product_url);",
    "CREATE INDEX IF NOT EXISTS idx_products_product_id ON products (product_id);",
    "CREATE INDEX IF NOT EXISTS idx_products_store_id ON products (store_id);",
    "CREATE INDEX IF NOT EXISTS idx_products_price ON products (price);",
    "CREATE INDEX IF NOT EXISTS idx_products_name_tsv ON products USING GIN (to_tsvector('simple', COALESCE(product_name, product, '')));",
]

PRICE_HISTORY_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS price_history (
    id BIGSERIAL PRIMARY KEY,
    query TEXT,
    min_price NUMERIC,
    max_price NUMERIC,
    mean_price NUMERIC,
    median_price NUMERIC,
    count INTEGER,
    product_id TEXT NOT NULL,
    store_id TEXT NOT NULL,
    price NUMERIC NOT NULL,
    recorded_at TIMESTAMPTZ DEFAULT NOW()
);
"""

PRICE_HISTORY_INDEX_SQL = [
    "CREATE INDEX IF NOT EXISTS idx_price_history_product_time ON price_history (product_id, recorded_at DESC);",
    "CREATE INDEX IF NOT EXISTS idx_price_history_store_time ON price_history (store_id, recorded_at DESC);",
]

PRICE_HISTORY_ALTER_SQL = [
    "ALTER TABLE price_history ADD COLUMN IF NOT EXISTS query TEXT;",
    "ALTER TABLE price_history ADD COLUMN IF NOT EXISTS min_price NUMERIC;",
    "ALTER TABLE price_history ADD COLUMN IF NOT EXISTS max_price NUMERIC;",
    "ALTER TABLE price_history ADD COLUMN IF NOT EXISTS mean_price NUMERIC;",
    "ALTER TABLE price_history ADD COLUMN IF NOT EXISTS median_price NUMERIC;",
    "ALTER TABLE price_history ADD COLUMN IF NOT EXISTS count INTEGER;",
    "ALTER TABLE price_history ADD COLUMN IF NOT EXISTS product_id TEXT;",
    "ALTER TABLE price_history ADD COLUMN IF NOT EXISTS store_id TEXT;",
    "ALTER TABLE price_history ADD COLUMN IF NOT EXISTS price NUMERIC;",
    "ALTER TABLE price_history ADD COLUMN IF NOT EXISTS recorded_at TIMESTAMPTZ DEFAULT NOW();",
]

SEARCH_TRENDS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS search_trends (
    query TEXT PRIMARY KEY,
    count INTEGER NOT NULL DEFAULT 0,
    last_seen TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

DOMAINS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS domains (
    id SERIAL PRIMARY KEY,
    domain TEXT UNIQUE,
    source TEXT,
    signals JSONB,
    discovered_at TIMESTAMPTZ DEFAULT NOW(),
    last_seen TIMESTAMPTZ DEFAULT NOW()
);
"""

DOMAINS_ALTER_SQL = [
    "ALTER TABLE domains ADD COLUMN IF NOT EXISTS domain TEXT;",
    "ALTER TABLE domains ADD COLUMN IF NOT EXISTS source TEXT;",
    "ALTER TABLE domains ADD COLUMN IF NOT EXISTS signals JSONB;",
    "ALTER TABLE domains ADD COLUMN IF NOT EXISTS discovered_at TIMESTAMPTZ DEFAULT NOW();",
    "ALTER TABLE domains ADD COLUMN IF NOT EXISTS last_seen TIMESTAMPTZ DEFAULT NOW();",
]


async def create_postgres_tables(conn) -> None:
    await conn.execute(PRODUCTS_TABLE_SQL)
    for stmt in PRODUCTS_ALTER_SQL:
        await conn.execute(stmt)
    for stmt in PRODUCTS_INDEX_SQL:
        await conn.execute(stmt)
    await conn.execute(DOMAINS_TABLE_SQL)
    for stmt in DOMAINS_ALTER_SQL:
        await conn.execute(stmt)
    await conn.execute(PRICE_HISTORY_TABLE_SQL)
    for stmt in PRICE_HISTORY_ALTER_SQL:
        await conn.execute(stmt)
    for stmt in PRICE_HISTORY_INDEX_SQL:
        await conn.execute(stmt)
    await conn.execute(SEARCH_TRENDS_TABLE_SQL)
