"""
routing_service.py - OSRM-based road distance and duration calculator.
Primary: public OSRM API (no API key required).
Secondary: MapTiler routing API (key-based, optional).
Fallback: Haversine estimate via utils.location_utils.
"""
from __future__ import annotations

import asyncio
import logging
import random

import httpx

from config import (
    MAPTILER_API_KEY,
    MAPTILER_BASE_URL,
    MAPTILER_CONNECT_TIMEOUT_SECONDS,
    MAPTILER_PROFILE,
    MAPTILER_READ_TIMEOUT_SECONDS,
    OSRM_BASE_URL,
    OSRM_CONNECT_TIMEOUT_SECONDS,
    OSRM_READ_TIMEOUT_SECONDS,
)
from utils.location_utils import calculate_haversine_distance

logger = logging.getLogger(__name__)

_client: httpx.AsyncClient | None = None
_client_lock = asyncio.Lock()
_request_timeout = httpx.Timeout(
    connect=max(10.0, float(OSRM_CONNECT_TIMEOUT_SECONDS)),
    read=max(25.0, float(OSRM_READ_TIMEOUT_SECONDS)),
    write=max(10.0, float(OSRM_READ_TIMEOUT_SECONDS)),
    pool=max(10.0, float(OSRM_CONNECT_TIMEOUT_SECONDS)),
)
_limits = httpx.Limits(max_connections=100, max_keepalive_connections=20)
_maptiler_client: httpx.AsyncClient | None = None
_maptiler_lock = asyncio.Lock()


async def _get_http_client() -> httpx.AsyncClient:
    """Return a shared async HTTP client for OSRM calls."""
    global _client
    if _client and not _client.is_closed:
        return _client

    async with _client_lock:
        if _client and not _client.is_closed:
            return _client
        _client = httpx.AsyncClient(
            base_url=OSRM_BASE_URL.rstrip("/"),
            timeout=_request_timeout,
            limits=_limits,
        )
        return _client


async def _get_maptiler_client() -> httpx.AsyncClient | None:
    """Return a shared async HTTP client for MapTiler calls."""
    if not (MAPTILER_API_KEY and MAPTILER_BASE_URL):
        return None

    global _maptiler_client
    if _maptiler_client and not _maptiler_client.is_closed:
        return _maptiler_client

    async with _maptiler_lock:
        if _maptiler_client and not _maptiler_client.is_closed:
            return _maptiler_client
        _maptiler_client = httpx.AsyncClient(
            base_url=MAPTILER_BASE_URL.rstrip("/"),
            timeout=httpx.Timeout(
                connect=max(10.0, float(MAPTILER_CONNECT_TIMEOUT_SECONDS)),
                read=max(25.0, float(MAPTILER_READ_TIMEOUT_SECONDS)),
                write=max(10.0, float(MAPTILER_READ_TIMEOUT_SECONDS)),
                pool=max(10.0, float(MAPTILER_CONNECT_TIMEOUT_SECONDS)),
            ),
            limits=_limits,
        )
        return _maptiler_client


def _retry_delay(attempt: int) -> float:
    return min(6.0, 0.6 * (2 ** max(0, attempt - 1)) + random.uniform(0.0, 0.4))


async def _retry_async(label: str, request_fn, max_attempts: int = 3):
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return await request_fn()
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            last_exc = exc
            if attempt >= max_attempts:
                break
            logger.warning("%s retry %s/%s after error: %s", label, attempt, max_attempts, exc)
            await asyncio.sleep(_retry_delay(attempt))
    raise last_exc or RuntimeError("Routing request failed after retries")


async def close_routing_client() -> None:
    """Close the shared HTTP client during app shutdown."""
    global _client, _maptiler_client
    if _client and not _client.is_closed:
        await _client.aclose()
    _client = None
    if _maptiler_client and not _maptiler_client.is_closed:
        await _maptiler_client.aclose()
    _maptiler_client = None


def _fallback_distance(
    start_lat: float,
    start_lon: float,
    end_lat: float,
    end_lon: float,
) -> dict:
    fallback = calculate_haversine_distance(start_lat, start_lon, end_lat, end_lon)
    return {
        "distance_km": fallback["distance_km"],
        "duration_min": fallback["duration_min"],
    }


async def get_route_distance(
    start_lat: float,
    start_lon: float,
    end_lat: float,
    end_lon: float,
) -> dict:
    """
    Query OSRM for road distance and duration.

    Coordinate order for OSRM is longitude,latitude.
    Retries once on failure and always falls back to Haversine.
    """
    path = f"/route/v1/driving/{start_lon},{start_lat};{end_lon},{end_lat}"
    params = {"overview": "false"}
    last_error: Exception | None = None

    async def _osrm_request():
        client = await _get_http_client()
        response = await client.get(path, params=params)
        if response.status_code in {429, 500, 502, 503, 504}:
            raise httpx.HTTPStatusError(
                f"OSRM HTTP {response.status_code}", request=response.request, response=response
            )
        response.raise_for_status()
        payload = response.json()
        routes = payload.get("routes") or []
        if not routes:
            raise ValueError("OSRM response missing routes")

        route = routes[0]
        distance_m = float(route.get("distance", 0.0))
        duration_s = float(route.get("duration", 0.0))
        if distance_m <= 0 or duration_s <= 0:
            raise ValueError("OSRM route distance/duration missing")

        return {
            "distance_km": round(distance_m / 1000, 2),
            "duration_min": round(duration_s / 60, 2),
        }

    try:
        return await _retry_async("OSRM", _osrm_request, max_attempts=3)
    except Exception as exc:
        last_error = exc

    if MAPTILER_API_KEY and MAPTILER_BASE_URL:
        try:
            client = await _get_maptiler_client()
            if client:
                profile = (MAPTILER_PROFILE or "driving").strip().lower()
                maptiler_path = f"/directions/v2/{profile}/{start_lon},{start_lat};{end_lon},{end_lat}"
                maptiler_params = {"overview": "false", "steps": "false", "key": MAPTILER_API_KEY}

                async def _maptiler_request():
                    response = await client.get(maptiler_path, params=maptiler_params)
                    if response.status_code in {429, 500, 502, 503, 504}:
                        raise httpx.HTTPStatusError(
                            f"MapTiler HTTP {response.status_code}",
                            request=response.request,
                            response=response,
                        )
                    response.raise_for_status()
                    payload = response.json()
                    routes = payload.get("routes") or []
                    if not routes:
                        raise ValueError("MapTiler response missing routes")
                    route = routes[0]
                    distance_m = float(route.get("distance", 0.0))
                    duration_s = float(route.get("duration", 0.0))
                    if distance_m <= 0 or duration_s <= 0:
                        raise ValueError("MapTiler route distance/duration missing")
                    return {
                        "distance_km": round(distance_m / 1000, 2),
                        "duration_min": round(duration_s / 60, 2),
                    }

                return await _retry_async("MapTiler", _maptiler_request, max_attempts=3)
        except Exception as exc:
            logger.warning("MapTiler routing failed: %s", exc)

    logger.warning("OSRM unavailable (%s). Using Haversine fallback.", last_error)
    return _fallback_distance(start_lat, start_lon, end_lat, end_lon)
