import asyncio
import asyncpg
import os
from dotenv import load_dotenv

load_dotenv()

async def check_domains():
    dsn = os.getenv("POSTGRES_DSN")
    print("DSN being used:", dsn)

    conn = await asyncpg.connect(dsn=dsn)

    count = await conn.fetchval("SELECT COUNT(*) FROM domains;")
    print("Total domains:", count)

    await conn.close()

asyncio.run(check_domains())