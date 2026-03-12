"""
search_suggestion_service.py
AI-assisted search suggestion generation using:
  - previous search trends
  - popular products
  - category relevance
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections import Counter, deque
from typing import Any

import requests

from pipeline.database import SEARCH_TRENDS_TABLE_SQL
from services.postgres_client import get_connection

logger = logging.getLogger(__name__)

_GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
_SUGGESTION_MODEL = os.environ.get(
    "SUGGESTION_AI_MODEL",
    os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"),
)
_SUGGESTION_AI_ENABLED = (
    os.environ.get("SUGGESTION_USE_AI", "true").strip().lower() in {"1", "true", "yes", "on"}
)
_CONNECT_TIMEOUT = float(os.environ.get("SUGGESTION_AI_CONNECT_TIMEOUT_SECONDS", "0.6"))
_READ_TIMEOUT = float(os.environ.get("SUGGESTION_AI_READ_TIMEOUT_SECONDS", "1.2"))

_TREND_HISTORY_MAX = int(os.environ.get("SUGGESTION_TREND_HISTORY_MAX", "1500"))
_TREND_TTL_SECONDS = int(os.environ.get("SUGGESTION_TREND_TTL_SECONDS", "604800"))  # 7 days
_TREND_LOCK = threading.Lock()
_TREND_HISTORY: deque[tuple[float, str]] = deque(maxlen=_TREND_HISTORY_MAX)
_TREND_COUNTS: Counter[str] = Counter()
_TREND_DB_READY = False

_CATEGORY_KEYWORDS = {
    "mobile": {
        "iphone",
        "phone",
        "mobile",
        "smartphone",
        "samsung",
        "galaxy",
        "pixel",
        "redmi",
        "redme",
        "realme",
        "infinix",
        "tecno",
        "qmobile",
        "itel",
        "nokia",
        "oneplus",
        "oppo",
        "vivo",
    },
    "laptop": {
        "laptop",
        "notebook",
        "macbook",
        "thinkpad",
        "ideapad",
        "vivobook",
        "inspiron",
        "xps",
        "victus",
        "nitro",
        "rog",
    },
    "tv": {"tv", "smart tv", "television", "oled", "qled", "bravia"},
    "headphone": {"headphone", "headphones", "earbuds", "airpods", "buds"},
    "tablet": {"tablet", "ipad", "tab"},
    "ac": {"ac", "aircon", "airconditioner", "inverter", "split", "ton"},
    "paints": {"paint", "paints", "emulsion", "primer", "enamel"},
    "cars": {"car", "sedan", "suv", "hatchback", "toyota", "honda", "suzuki"},
    "bikes": {"bike", "bikes", "motorcycle", "yamaha", "bajaj", "cg125", "cd70"},
}

# Static seeds removed to ensure suggestions are strictly based on DB contents.

_STOP_WORDS = {
    "official",
    "pta",
    "approved",
    "with",
    "for",
    "the",
    "and",
    "of",
    "new",
    "original",
    "warranty",
    "box",
    "pack",
}

_WORD_CASE_MAP = {
    "iphone": "iPhone",
    "s24": "S24",
    "s23": "S23",
    "s22": "S22",
    "s21": "S21",
    "pixel": "Pixel",
    "qmobile": "QMobile",
    "realme": "Realme",
    "redme": "Redmi",
    "redmi": "Redmi",
    "tv": "TV",
    "oled": "OLED",
    "qled": "QLED",
    "ssd": "SSD",
    "ram": "RAM",
    "ps5": "PS5",
    "xbox": "Xbox",
    "airpods": "AirPods",
    "macbook": "MacBook",
}


def _normalize_text(value: str | None) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _tokens(value: str | None) -> list[str]:
    return [token for token in re.findall(r"[a-z0-9]+", _normalize_text(value)) if token]


def _clean_label(value: str | None) -> str:
    normalized = _normalize_text(value)
    if not normalized:
        return ""

    parts = [token for token in _tokens(normalized) if token not in _STOP_WORDS]
    if not parts:
        parts = _tokens(normalized)

    trimmed = " ".join(parts[:6])
    if not trimmed:
        return ""

    display: list[str] = []
    for token in _tokens(trimmed):
        if token in _WORD_CASE_MAP:
            display.append(_WORD_CASE_MAP[token])
        elif token.isdigit():
            display.append(token)
        else:
            display.append(token.capitalize())
    return " ".join(display)


def _infer_categories(query: str) -> set[str]:
    token_set = set(_tokens(query))
    categories = set()

    for category, keywords in _CATEGORY_KEYWORDS.items():
        if token_set & keywords:
            categories.add(category)

    # Fallback: common single-token cues.
    if "iphone" in token_set or "galaxy" in token_set or "pixel" in token_set:
        categories.add("mobile")

    return categories


def _purge_stale_locked(now_ts: float) -> None:
    cutoff = now_ts - float(_TREND_TTL_SECONDS)
    while _TREND_HISTORY and _TREND_HISTORY[0][0] < cutoff:
        _, old_query = _TREND_HISTORY.popleft()
        _TREND_COUNTS[old_query] -= 1
        if _TREND_COUNTS[old_query] <= 0:
            _TREND_COUNTS.pop(old_query, None)


def _ensure_trend_table() -> None:
    global _TREND_DB_READY
    if _TREND_DB_READY:
        return
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(SEARCH_TRENDS_TABLE_SQL)
            conn.commit()
        _TREND_DB_READY = True
    except Exception as exc:
        logger.debug("Search trend table init failed: %s", exc)


def track_search_query(query: str) -> None:
    cleaned = _normalize_text(query)
    if not cleaned:
        return

    _ensure_trend_table()
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO search_trends (query, count, last_seen)
                    VALUES (%s, 1, NOW())
                    ON CONFLICT (query) DO UPDATE
                    SET count = search_trends.count + 1,
                        last_seen = NOW();
                    """,
                    (cleaned,),
                )
            conn.commit()
        return
    except Exception as exc:
        logger.debug("Postgres trend update failed: %s", exc)

    now_ts = time.time()
    with _TREND_LOCK:
        _purge_stale_locked(now_ts)
        _TREND_HISTORY.append((now_ts, cleaned))
        _TREND_COUNTS[cleaned] += 1


def _trend_candidates(query: str) -> list[tuple[str, float]]:
    query_norm = _normalize_text(query)
    query_tokens = set(_tokens(query_norm))

    _ensure_trend_table()
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT query, count, EXTRACT(EPOCH FROM (NOW() - last_seen)) as age_seconds
                    FROM search_trends
                    WHERE last_seen >= NOW() - INTERVAL %s
                    ORDER BY count DESC
                    LIMIT 80
                    """,
                    (f"{_TREND_TTL_SECONDS} seconds",),
                )
                rows = cur.fetchall()
        ranked = [(row[0], int(row[1]), float(row[2] or 0)) for row in rows]
    except Exception as exc:
        logger.debug("Postgres trend read failed: %s", exc)
        with _TREND_LOCK:
            _purge_stale_locked(time.time())
            ranked = [(q, c, 999.0) for q, c in _TREND_COUNTS.most_common(80)]

    out: list[tuple[str, float]] = []
    for trend_query, count, age_seconds in ranked:
        trend_tokens = set(_tokens(trend_query))
        if query_tokens:
            overlap = len(query_tokens & trend_tokens)
            if overlap == 0 and query_norm not in trend_query:
                continue
        else:
            overlap = 0

        recency_bonus = max(0.0, 1.0 - (age_seconds / float(_TREND_TTL_SECONDS)))
        score = (float(count) * 1.1) + (float(overlap) * 1.8) + recency_bonus
        out.append((trend_query, score))

    return out


def _category_match_score(text: str, categories: set[str]) -> float:
    if not categories:
        return 0.0

    token_set = set(_tokens(text))
    score = 0.0
    for category in categories:
        keywords = _CATEGORY_KEYWORDS.get(category, set())
        if token_set & keywords:
            score += 1.0
    return score


def _safe_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _product_candidates(query: str, popular_products: list[dict] | None) -> list[tuple[str, float]]:
    items = popular_products or []
    if not items:
        return []

    query_norm = _normalize_text(query)
    query_tokens = set(_tokens(query_norm))
    categories = _infer_categories(query_norm)

    scored: list[tuple[str, float]] = []
    for product in items[:500]:
        raw_name = str(product.get("product") or product.get("name") or "").strip()
        if not raw_name:
            continue
        normalized_name = _normalize_text(raw_name)
        if not normalized_name:
            continue

        name_tokens = set(_tokens(normalized_name))
        overlap = len(query_tokens & name_tokens)
        contains = 1.0 if query_norm and query_norm in normalized_name else 0.0
        category_bonus = _category_match_score(normalized_name, categories)
        rating = min(5.0, max(0.0, _safe_float(product.get("rating"))))
        reviews = max(0.0, _safe_float(product.get("reviews")))
        popularity = (rating * 0.4) + min(2.2, reviews / 120.0)

        if query_tokens:
            if overlap == 0 and contains == 0.0 and category_bonus <= 0:
                continue

        score = (overlap * 2.0) + (contains * 2.2) + category_bonus + popularity
        scored.append((raw_name, score))

    return scored


def _seed_candidates(query: str) -> list[tuple[str, float]]:
    categories = _infer_categories(query)
    out: list[tuple[str, float]] = []
    if categories:
        for category in categories:
            seeds = _CATEGORY_SEEDS.get(category, [])
            for idx, label in enumerate(seeds):
                out.append((label, 4.5 - (idx * 0.18)))
    else:
        for idx, label in enumerate(_GENERIC_SEEDS):
            out.append((label, 2.8 - (idx * 0.1)))
    return out


def _merge_candidates(candidates: list[tuple[str, float]]) -> list[str]:
    bucket: dict[str, tuple[str, float]] = {}
    for raw_label, score in candidates:
        label = _clean_label(raw_label)
        if not label:
            continue
        key = _normalize_text(label)
        prev = bucket.get(key)
        if prev is None or score > prev[1]:
            bucket[key] = (label, score)

    ranked = sorted(bucket.values(), key=lambda row: row[1], reverse=True)
    return [label for label, _ in ranked]


def _extract_json_object(text: str) -> dict | None:
    if not text:
        return None

    payload = text.strip()
    try:
        return json.loads(payload)
    except (json.JSONDecodeError, TypeError):
        pass

    start = payload.find("{")
    end = payload.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None

    try:
        return json.loads(payload[start : end + 1])
    except (json.JSONDecodeError, TypeError):
        return None


def _ai_refine(
    query: str,
    merged_candidates: list[str],
    trend_candidates: list[str],
    limit: int,
) -> list[str] | None:
    if not _SUGGESTION_AI_ENABLED:
        return None

    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        return None

    prompt = (
        "You generate ecommerce search suggestions.\n"
        "Return strict JSON only with key suggestions: {\"suggestions\": [..]}.\n"
        f"User query: {query}\n"
        f"Top trend candidates: {trend_candidates[:12]}\n"
        f"Top product/popularity candidates: {merged_candidates[:20]}\n"
        "Rules:\n"
        "- Keep suggestions concise (2-5 words).\n"
        "- Include both direct and related category suggestions.\n"
        f"- Return at most {limit} suggestions.\n"
        "- No duplicates."
    )

    payload = {
        "model": _SUGGESTION_MODEL,
        "messages": [
            {"role": "system", "content": "You rank search suggestions for shopping queries."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "max_tokens": 160,
        "response_format": {"type": "json_object"},
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        response = requests.post(
            _GROQ_URL,
            headers=headers,
            json=payload,
            timeout=(max(0.2, _CONNECT_TIMEOUT), max(0.3, _READ_TIMEOUT)),
        )
        response.raise_for_status()
        content = (response.json().get("choices") or [{}])[0].get("message", {}).get("content", "")
        parsed = _extract_json_object(content)
        if not isinstance(parsed, dict):
            return None

        raw_items = parsed.get("suggestions")
        if not isinstance(raw_items, list):
            return None

        cleaned = []
        for item in raw_items:
            label = _clean_label(str(item))
            if label and len(label) <= 60:
                cleaned.append(label)

        if not cleaned:
            return None
        return cleaned[:limit]
    except Exception as exc:
        logger.debug("AI suggestion refinement failed: %s", exc)
        return None


def generate_search_suggestions(
    query: str,
    popular_products: list[dict] | None = None,
    limit: int = 8,
) -> list[str]:
    """
    Generate search suggestions using:
      - database-backed product names only
    """
    clean_query = _normalize_text(query)
    limit = max(1, min(12, int(limit or 8)))

    # Prefer DB-backed suggestion search (strictly from available products).
    try:
        from services.product_data_service import suggest_products

        db_suggestions = suggest_products(clean_query, limit=limit)
        if db_suggestions:
            return db_suggestions[:limit]
    except Exception:
        db_suggestions = []

    # Fallback to in-memory popular products snapshot (still DB-derived).
    product_scored = _product_candidates(clean_query, popular_products)
    merged = _merge_candidates(product_scored)

    return merged[:limit]
