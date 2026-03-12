from __future__ import annotations

import time

import requests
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
    timeout: tuple[float, float] = (10.0, 25.0),
    max_attempts: int = 3,
) -> dict | None:
    if not (base_url and api_key):
        return None

    url = (
        f"{base_url.rstrip('/')}/directions/v2/{profile}/"
        f"{start_lon},{start_lat};{end_lon},{end_lat}"
    )
    params = {"key": api_key}

    attempts = max(1, int(max_attempts))
    for attempt in range(1, attempts + 1):
        try:
            response = requests.get(url, params=params, timeout=timeout)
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
            if attempt >= attempts:
                logger.error("MapTiler routing failed: %s", exc)
                return None
            time.sleep(min(1.5 * attempt, 4.0))
