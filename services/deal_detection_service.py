"""
Deterministic deal detection based on historical price averages.
"""
from __future__ import annotations

from typing import Any

from services.postgres_client import get_connection
from services.price_history_service import get_price_stats

_DEAL_THRESHOLD = 0.90
_DEFAULT_MESSAGE = "Deal alert: price dropped {discount}% below 30-day average."


def detect_deal(product_id: str, current_price: float | int | None) -> dict[str, Any]:
    """
    Detect whether current price is an unusually strong deal.

    Logic:
      if current_price < historical_average * 0.9 => AI Deal
    """
    base = {
        "deal_detected": False,
        "discount_percent": 0,
        "ai_message": None,
    }

    if not product_id or current_price is None:
        return base

    try:
        price_now = float(current_price)
    except (TypeError, ValueError):
        return base

    if price_now <= 0:
        return base

    stats = get_price_stats(product_id, days=30)
    avg_price = stats.get("avg_price")
    if avg_price is None:
        return base

    try:
        historical_avg = float(avg_price)
    except (TypeError, ValueError):
        return base

    if historical_avg <= 0:
        return base

    if price_now < historical_avg * _DEAL_THRESHOLD:
        discount = int(round((1 - (price_now / historical_avg)) * 100))
        discount = max(1, discount)
        return {
            "deal_detected": True,
            "discount_percent": discount,
            "ai_message": _DEFAULT_MESSAGE.format(discount=discount),
        }

    return base


def get_top_deals(*, days: int = 30, limit: int = 20) -> list[dict[str, Any]]:
    """
    Return top discounted products based on last 30 days average.
    """
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    WITH recent AS (
                        SELECT product_id, store_id, price, recorded_at
                        FROM price_history
                        WHERE recorded_at >= NOW() - INTERVAL %s
                    ),
                    avg_prices AS (
                        SELECT product_id, AVG(price) AS avg_price
                        FROM recent
                        GROUP BY product_id
                    ),
                    latest AS (
                        SELECT DISTINCT ON (product_id)
                            product_id, store_id, price AS current_price, recorded_at
                        FROM recent
                        ORDER BY product_id, recorded_at DESC
                    ),
                    deals AS (
                        SELECT
                            l.product_id,
                            l.store_id,
                            l.current_price,
                            a.avg_price,
                            ((a.avg_price - l.current_price) / a.avg_price) * 100 AS discount_percent
                        FROM latest l
                        JOIN avg_prices a ON a.product_id = l.product_id
                        WHERE l.current_price < a.avg_price * %s
                    )
                    SELECT
                        d.product_id,
                        d.store_id,
                        d.current_price,
                        d.avg_price,
                        d.discount_percent,
                        COALESCE(p.product_name, p.product) AS product_name,
                        COALESCE(p.store_name, p.store) AS store_name,
                        COALESCE(p.product_url, p.url) AS product_url
                    FROM deals d
                    LEFT JOIN LATERAL (
                        SELECT product_name, product, store_name, store, product_url, url, price, crawled_at
                        FROM products
                        WHERE product_id = d.product_id
                          AND (store_id = d.store_id OR store_id IS NULL)
                        ORDER BY price ASC NULLS LAST, crawled_at DESC
                        LIMIT 1
                    ) p ON true
                    ORDER BY d.discount_percent DESC
                    LIMIT %s
                    """,
                    (f"{max(1, int(days))} days", _DEAL_THRESHOLD, limit),
                )
                rows = cur.fetchall()
    except Exception:
        return []

    deals: list[dict[str, Any]] = []
    for row in rows:
        deals.append(
            {
                "product_id": row[0],
                "store_id": row[1],
                "current_price": float(row[2]) if row[2] is not None else None,
                "avg_price": float(row[3]) if row[3] is not None else None,
                "discount_percent": int(round(row[4] or 0)),
                "product": row[5],
                "store": row[6],
                "product_url": row[7],
            }
        )
    return deals
