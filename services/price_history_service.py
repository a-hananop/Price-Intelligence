"""
price_history_service.py
PostgreSQL-backed price history tracker for product_id/store_id snapshots.
"""
from __future__ import annotations

import statistics
import threading
from typing import Any

from pipeline.database import PRICE_HISTORY_TABLE_SQL
from services.postgres_client import get_connection
from services.product_match_service import compute_product_identity
from utils.logger import get_logger


logger = get_logger("services.price_history")

_TABLE_READY = False
_TABLE_LOCK = threading.Lock()


def _ensure_table() -> None:
    global _TABLE_READY
    if _TABLE_READY:
        return
    with _TABLE_LOCK:
        if _TABLE_READY:
            return
        try:
            with get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(PRICE_HISTORY_TABLE_SQL)
                conn.commit()
            _TABLE_READY = True
        except Exception as exc:
            logger.warning("Price history table init failed: %s", exc)


def record_price(product_id: str, store_id: str, price: float | int | None) -> None:
    if not product_id or not store_id or price is None:
        return
    try:
        numeric = float(price)
    except (TypeError, ValueError):
        return
    if numeric <= 0:
        return

    _ensure_table()
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO price_history (product_id, store_id, price, recorded_at)
                    VALUES (%s, %s, %s, NOW())
                    """,
                    (product_id, store_id, numeric),
                )
            conn.commit()
    except Exception as exc:
        logger.warning("Price history insert failed: %s", exc)


def get_product_history(product_id: str, *, days: int = 30, limit: int = 1000) -> list[dict[str, Any]]:
    if not product_id:
        return []
    _ensure_table()

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT product_id, store_id, price, recorded_at
                    FROM price_history
                    WHERE product_id = %s
                      AND recorded_at >= NOW() - INTERVAL %s
                    ORDER BY recorded_at DESC
                    LIMIT %s
                    """,
                    (product_id, f"{max(1, int(days))} days", limit),
                )
                rows = cur.fetchall()
    except Exception as exc:
        logger.warning("Price history read failed: %s", exc)
        return []

    return [
        {
            "product_id": row[0],
            "store_id": row[1],
            "price": float(row[2]) if row[2] is not None else None,
            "timestamp": row[3],
        }
        for row in rows
    ]


def get_price_stats(product_id: str, *, days: int = 30) -> dict[str, Any]:
    if not product_id:
        return {"avg_price": None, "min_price": None, "max_price": None, "count": 0}
    _ensure_table()
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT AVG(price), MIN(price), MAX(price), COUNT(*)
                    FROM price_history
                    WHERE product_id = %s
                      AND recorded_at >= NOW() - INTERVAL %s
                    """,
                    (product_id, f"{max(1, int(days))} days"),
                )
                row = cur.fetchone()
        if not row:
            return {"avg_price": None, "min_price": None, "max_price": None, "count": 0}
        return {
            "avg_price": float(row[0]) if row[0] is not None else None,
            "min_price": float(row[1]) if row[1] is not None else None,
            "max_price": float(row[2]) if row[2] is not None else None,
            "count": int(row[3] or 0),
        }
    except Exception as exc:
        logger.warning("Price stats read failed: %s", exc)
        return {"avg_price": None, "min_price": None, "max_price": None, "count": 0}


def record_prices(query: str, prices: list[float]) -> None:
    """
    Compatibility no-op: historical prices should come from crawler snapshots.
    """
    _ = query, prices
    return None


def get_trend(query: str) -> dict[str, Any]:
    """
    Compatibility trend helper: map a query/name to product_id and compute
    basic trend stats from price_history.
    """
    if not query:
        return {
            "direction": "unknown",
            "confidence": 0.0,
            "data_points": 0,
            "avg_price": None,
            "price_range": None,
        }

    _ensure_table()
    product_id = None
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM price_history WHERE product_id = %s LIMIT 1",
                    (query,),
                )
                exists = cur.fetchone() is not None
            if exists:
                product_id = query
    except Exception:
        product_id = None

    if not product_id:
        product_id = compute_product_identity(query).get("product_id")
    if not product_id:
        return {
            "direction": "unknown",
            "confidence": 0.0,
            "data_points": 0,
            "avg_price": None,
            "price_range": None,
        }

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT price, recorded_at
                    FROM price_history
                    WHERE product_id = %s
                      AND recorded_at >= NOW() - INTERVAL '30 days'
                    ORDER BY recorded_at ASC
                    LIMIT 50
                    """,
                    (product_id,),
                )
                rows = cur.fetchall()
    except Exception as exc:
        logger.warning("Price history read failed: %s", exc)
        rows = []

    if not rows:
        return {
            "direction": "unknown",
            "confidence": 0.0,
            "data_points": 0,
            "avg_price": None,
            "price_range": None,
        }

    prices = [float(r[0]) for r in rows if r[0] is not None]
    if not prices:
        return {
            "direction": "unknown",
            "confidence": 0.0,
            "data_points": len(rows),
            "avg_price": None,
            "price_range": None,
        }

    if len(prices) < 2:
        return {
            "direction": "unknown",
            "confidence": 0.0,
            "data_points": len(prices),
            "avg_price": round(prices[0], 2),
            "price_range": {"min": round(prices[0], 2), "max": round(prices[0], 2)},
        }

    n = len(prices)
    x_vals = list(range(n))
    x_mean = statistics.mean(x_vals)
    y_mean = statistics.mean(prices)
    numerator = sum((x - x_mean) * (y - y_mean) for x, y in zip(x_vals, prices))
    denominator = sum((x - x_mean) ** 2 for x in x_vals)
    slope = numerator / denominator if denominator else 0.0
    relative_slope = slope / y_mean if y_mean else 0.0

    if relative_slope > 0.02:
        direction = "rising"
    elif relative_slope < -0.02:
        direction = "falling"
    else:
        direction = "stable"

    confidence = min(1.0, len(prices) / 10) * min(1.0, abs(relative_slope) * 20)
    confidence = round(max(0.1, min(1.0, confidence + 0.3)), 2)

    return {
        "direction": direction,
        "confidence": confidence,
        "data_points": len(prices),
        "avg_price": round(y_mean, 2),
        "price_range": {"min": round(min(prices), 2), "max": round(max(prices), 2)},
    }
