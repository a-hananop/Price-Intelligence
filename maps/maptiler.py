from __future__ import annotations

from typing import Any

from scraper.http_client import HttpClient, HttpClientConfig
from scraper.retry import RetryPolicy
from utils.logger import get_logger


logger = get_logger("maps.maptiler")


def get_maptiler_route(
    base_url: str,
    api_key: str,
    profile: str,
    start_lat: float,
    start_lon: float,
    end_lat: float,
    end_lon: float,
    client: HttpClient | None = None,
) -> dict | None:
    if not (base_url and api_key):
        return None

    url = (
        f"{base_url.rstrip('/')}/directions/v2/{profile}/"
        f"{start_lon},{start_lat};{end_lon},{end_lat}"
    )
    params = {"key": api_key}

    http = client or HttpClient(
        config=HttpClientConfig(timeout=(10.0, 25.0), rotate_user_agent=False),
        retry_policy=RetryPolicy(max_attempts=3),
    )
    try:
        response = http.get(url, params=params)
        response.raise_for_status()
        payload = response.json() or {}
        routes = payload.get("routes") or []
        if not routes:
            logger.warning("MapTiler response missing routes")
            return None
        first = routes[0] or {}
        distance_km = float(first.get("distance", 0.0)) / 1000.0
        duration_min = float(first.get("duration", 0.0)) / 60.0
        if distance_km <= 0 or duration_min <= 0:
            logger.warning("MapTiler route distance/duration invalid")
            return None
        return {
            "distance_km": round(distance_km, 2),
            "duration_min": round(duration_min, 1),
            "via": "maptiler",
        }
    except Exception as exc:
        logger.error("MapTiler routing failed: %s", exc)
        return None

