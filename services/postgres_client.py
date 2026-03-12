from __future__ import annotations

import os
from contextlib import contextmanager

from dotenv import load_dotenv

@contextmanager
def get_connection():
    load_dotenv()
    dsn = os.getenv("POSTGRES_DSN", "").strip()
    if not dsn:
        raise RuntimeError("POSTGRES_DSN is not set")
    try:
        import psycopg2  # type: ignore
    except Exception as exc:
        raise RuntimeError(f"psycopg2 is required: {exc}") from exc

    conn = psycopg2.connect(dsn)
    try:
        yield conn
    finally:
        conn.close()
