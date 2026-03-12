import os
import asyncio
import logging

import asyncpg
from dotenv import load_dotenv

import run_crawler

# configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def load_env() -> str:
    """Load environment variables from a .env file."""
    load_dotenv()
    dsn = os.getenv("POSTGRES_DSN")
    if not dsn:
        raise RuntimeError("POSTGRES_DSN not found in environment")
    return dsn


async def _load_seed_domains(conn: asyncpg.Connection) -> list[str]:
    rows = await conn.fetch("SELECT domain FROM domains ORDER BY domain;")
    return [row["domain"] for row in rows if row.get("domain")]


async def main() -> None:
    dsn = load_env()
    logger.info("Connecting to PostgreSQL database")
    conn = await asyncpg.connect(dsn)
    try:
        logger.info("PostgreSQL connection verified")
        seed_domains = await _load_seed_domains(conn)
        if seed_domains:
            logger.info("Running crawler using %s seeded domains from the database", len(seed_domains))
            await run_crawler.run(seed_domains=seed_domains)
        else:
            logger.info("No domains found in DB. Running discovery-based crawl.")
            await run_crawler.run(seed_domains=None)
    finally:
        await conn.close()
        logger.info("Database connection closed")


if __name__ == "__main__":
    asyncio.run(main())
