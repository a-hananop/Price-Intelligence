import asyncio
import hashlib
import os
import re
from decimal import Decimal, InvalidOperation
from typing import Iterable, List, Tuple
from urllib.parse import urljoin, urlparse

import aiohttp
import asyncpg
from bs4 import BeautifulSoup
from dotenv import load_dotenv

from pipeline.database import create_postgres_tables
from services.product_match_service import compute_product_identity


SEED_DOMAINS = [
    "daraz.pk",
    "priceoye.pk",
    "mega.pk",
    "telemart.pk",
    "homeshopping.pk",
    "shophive.com",
]


def normalize_price(text: str) -> Decimal | None:
    if not text:
        return None
    cleaned = text.replace(",", " ")
    match = re.search(r"(\d[\d\s]*\.?\d*)", cleaned)
    if not match:
        return None
    number = match.group(1).replace(" ", "")
    try:
        value = Decimal(number)
    except InvalidOperation:
        return None
    if value <= 0:
        return None
    return value


def unique_products(products: Iterable[dict]) -> List[dict]:
    seen = set()
    deduped = []
    for product in products:
        name = str(product.get("name") or "").strip()
        price = product.get("price")
        if not name or price is None:
            continue
        key = (name.lower(), str(price), product.get("url") or "")
        if key in seen:
            continue
        seen.add(key)
        deduped.append(product)
    return deduped


def _extract_domain(product_url: str, fallback: str) -> str:
    parsed = urlparse(product_url or "")
    if parsed.netloc:
        return parsed.netloc.lower()
    candidate = (fallback or "").strip().lower()
    if "." in candidate and " " not in candidate:
        return candidate
    return ""


def _store_id(store_name: str, store_domain: str) -> str:
    base = (store_domain or store_name or "unknown").strip().lower()
    digest = hashlib.sha1(base.encode("utf-8")).hexdigest()[:12]
    slug = base.replace(" ", "_")[:32] or "store"
    return f"{slug}_{digest}"


def _fallback_product_url(store_id: str, name: str) -> str:
    fallback_key = hashlib.sha1(f"{store_id}|{name}".encode("utf-8")).hexdigest()[:16]
    return f"urn:product:{fallback_key}"


def _extract_link(tag, base_url: str) -> str:
    if tag is None:
        return ""
    if tag.get("href"):
        return urljoin(base_url, str(tag.get("href")))
    for attr in ("data-url", "data-href"):
        if tag.get(attr):
            return urljoin(base_url, str(tag.get(attr)))
    link = tag.find("a", href=True)
    if link and link.get("href"):
        return urljoin(base_url, str(link.get("href")))
    return ""


def _extract_image(tag, base_url: str) -> str:
    if tag is None:
        return ""
    if tag.get("data-image"):
        return urljoin(base_url, str(tag.get("data-image")))
    img = tag.find("img")
    if img and img.get("src"):
        return urljoin(base_url, str(img.get("src")))
    return ""


def extract_products_from_html(html: str, base_url: str) -> List[dict]:
    soup = BeautifulSoup(html, "html.parser")
    products: List[dict] = []

    # Heuristic 1: elements that already carry product data attributes
    for tag in soup.find_all(attrs={"data-price": True}):
        price = normalize_price(tag.get("data-price", ""))
        if price is None:
            continue
        name = (
            tag.get("data-name")
            or tag.get("data-title")
            or tag.get("data-product-name")
            or tag.get_text(strip=True)
        )
        if not name:
            continue
        products.append(
            {
                "name": name,
                "price": price,
                "url": _extract_link(tag, base_url),
                "image": _extract_image(tag, base_url),
            }
        )

    # Heuristic 2: product cards with title/name and price classes
    card_selectors = ['[class*="product"]', '[class*="item"]', '[class*="card"]']
    for card in soup.select(",".join(card_selectors)):
        name_el = card.select_one('[class*="title"], [class*="name"]')
        price_el = card.select_one('[class*="price"]')
        if not (name_el and price_el):
            continue
        price = normalize_price(price_el.get_text(strip=True))
        if price is None:
            continue
        name = name_el.get_text(strip=True)
        if not name:
            continue
        products.append(
            {
                "name": name,
                "price": price,
                "url": _extract_link(card, base_url),
                "image": _extract_image(card, base_url),
            }
        )

    return unique_products(products)


async def ensure_tables(conn: asyncpg.Connection) -> None:
    await create_postgres_tables(conn)
    print("Tables ensured: domains, products, price_history, search_trends")


async def seed_domains(conn: asyncpg.Connection) -> int:
    before = await conn.fetchval("SELECT COUNT(*) FROM domains;")
    await conn.executemany(
        """
        INSERT INTO domains (domain, source)
        VALUES ($1, $2)
        ON CONFLICT (domain) DO NOTHING;
        """,
        [(domain, "seed") for domain in SEED_DOMAINS],
    )
    after = await conn.fetchval("SELECT COUNT(*) FROM domains;")
    seeded = int(after) - int(before)
    print(f"Domains seeded: {seeded}")
    return seeded


async def fetch_html(session: aiohttp.ClientSession, domain: str) -> Tuple[str | None, str | None]:
    headers = {"User-Agent": "price-intelligence-bot/1.0"}
    for scheme in ("https", "http"):
        url = f"{scheme}://{domain}"
        try:
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status >= 400:
                    continue
                html = await resp.text()
                return html, str(resp.url)
        except Exception:
            continue
    return None, None


async def scrape_domain(session: aiohttp.ClientSession, domain: str) -> List[dict]:
    html, base_url = await fetch_html(session, domain)
    if not html or not base_url:
        print(f"[{domain}] Failed to fetch HTML")
        return []
    products = extract_products_from_html(html, base_url)
    max_products = int(os.getenv("CRAWL_MAX_PRODUCTS_PER_DOMAIN", "30"))
    limited = products[:max_products]
    print(f"[{domain}] Products discovered: {len(limited)}")
    return limited


def build_payload(product: dict, domain: str) -> dict:
    name = str(product.get("name") or "").strip()
    price = product.get("price")
    product_url = str(product.get("url") or "").strip()
    image = str(product.get("image") or "").strip()

    identity = compute_product_identity(name) if name else {}
    store_name = domain
    store_domain = domain
    store_id = _store_id(store_name, store_domain)

    if not product_url and name:
        product_url = _fallback_product_url(store_id, name)

    domain_value = _extract_domain(product_url, store_domain) or store_domain

    return {
        "domain": domain_value,
        "product_id": identity.get("product_id"),
        "product_name": name,
        "brand": identity.get("brand"),
        "model": identity.get("model"),
        "store_id": store_id,
        "store_name": store_name,
        "store_domain": store_domain,
        "product": name,
        "store": store_name,
        "price": price,
        "currency": "PKR",
        "product_url": product_url,
        "url": product_url,
        "category": "",
        "image": image,
        "image_url": image,
        "city": "",
        "address": "",
        "phone": "",
    }


async def upsert_products(
    conn: asyncpg.Connection,
    domain: str,
    products: Iterable[dict],
) -> int:
    processed = 0
    async with conn.transaction():
        for product in products:
            payload = build_payload(product, domain)
            if not payload.get("product_name") or payload.get("price") is None:
                continue

            prev_price = None
            if payload.get("product_url"):
                row = await conn.fetchrow(
                    "SELECT price FROM products WHERE product_url = $1;",
                    payload["product_url"],
                )
                if row:
                    prev_price = row["price"]

            await conn.execute(
                """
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
                """,
                payload["domain"],
                payload["product_id"],
                payload["product_name"],
                payload["brand"],
                payload["model"],
                payload["store_id"],
                payload["store_name"],
                payload["store_domain"],
                payload["product"],
                payload["store"],
                payload["price"],
                payload["currency"],
                payload["product_url"],
                payload["url"],
                payload["category"],
                payload["image"],
                payload["image_url"],
                payload["city"],
                payload["address"],
                payload["phone"],
            )

            if prev_price is not None and payload.get("price") is not None:
                try:
                    if Decimal(str(prev_price)) != Decimal(str(payload["price"])):
                        await conn.execute(
                            """
                            INSERT INTO price_history (product_id, store_id, price, recorded_at)
                            VALUES ($1, $2, $3, NOW());
                            """,
                            payload.get("product_id"),
                            payload.get("store_id"),
                            payload.get("price"),
                        )
                except InvalidOperation:
                    pass

            processed += 1
    return processed


async def crawl_domains(pool: asyncpg.Pool) -> int:
    domains = await pool.fetch("SELECT domain FROM domains;")
    if not domains:
        print("No domains found to crawl.")
        return 0

    concurrency = int(os.getenv("CRAWL_CONCURRENCY", "4"))
    semaphore = asyncio.Semaphore(concurrency)
    total_processed = 0

    async with aiohttp.ClientSession() as session:
        async def crawl_one(domain: str) -> int:
            async with semaphore:
                products = await scrape_domain(session, domain)
                if not products:
                    return 0
                async with pool.acquire() as conn:
                    return await upsert_products(conn, domain, products)

        tasks = [crawl_one(row["domain"]) for row in domains]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    for result in results:
        if isinstance(result, Exception):
            continue
        total_processed += int(result)

    print(f"Products processed this round: {total_processed}")
    return total_processed


async def crawler_loop(pool: asyncpg.Pool) -> None:
    interval = int(os.getenv("CRAWL_INTERVAL_SECONDS", "300"))
    max_rounds = int(os.getenv("CRAWL_MAX_ROUNDS", "1"))
    round_num = 0

    while True:
        round_num += 1
        print(f"Starting crawl round {round_num}")
        await crawl_domains(pool)

        if max_rounds > 0 and round_num >= max_rounds:
            print("Crawler loop complete.")
            break
        await asyncio.sleep(interval)


async def main() -> None:
    load_dotenv()
    dsn = os.getenv("POSTGRES_DSN")
    if not dsn:
        raise RuntimeError("POSTGRES_DSN is not set in the .env file.")

    pool = await asyncpg.create_pool(dsn=dsn, min_size=1, max_size=6)
    async with pool.acquire() as conn:
        print("PostgreSQL connection verified.")
        await ensure_tables(conn)
        await seed_domains(conn)

    await crawler_loop(pool)
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
