"""Deterministic distance, delivery fee, and non-negative ETA calculation model."""

import math

EARTH_RADIUS_KM = 6371.0
URBAN_ROUTING_FACTOR = 1.25
RIDER_SPEED_KM_PER_MIN = 0.4  # 24 km/h urban average
MIN_TRAVEL_MINUTES = 5
DISPATCH_BUFFER_MINUTES = 3


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute straight-line great-circle distance in kilometers."""
    for v in (lat1, lng1, lat2, lng2):
        if v is None or isinstance(v, bool) or not math.isfinite(float(v)):
            raise ValueError("Coordinates must be finite numbers.")
    phi1, phi2 = math.radians(float(lat1)), math.radians(float(lat2))
    dphi = math.radians(float(lat2) - float(lat1))
    dlambda = math.radians(float(lng2) - float(lng1))
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    a = min(1.0, max(0.0, a))
    return max(0.0, 2 * EARTH_RADIUS_KM * math.atan2(math.sqrt(a), math.sqrt(1 - a)))


def compute_road_distance_km(
    rest_lat: float, rest_lng: float, user_lat: float, user_lng: float
) -> float:
    """Estimate urban road distance using Haversine * 1.25 routing factor."""
    return round(max(0.0, haversine_km(rest_lat, rest_lng, user_lat, user_lng) * URBAN_ROUTING_FACTOR), 2)


def compute_delivery_fee(road_distance_km: float) -> int:
    """Deterministic distance-tiered delivery fee in INR."""
    safe_dist = (
        max(0.0, float(road_distance_km))
        if (road_distance_km is not None and not isinstance(road_distance_km, bool) and math.isfinite(float(road_distance_km)))
        else 0.0
    )
    if safe_dist <= 3.0:
        return 20
    if safe_dist <= 6.0:
        return 30
    return 45


def compute_eta_breakdown(prep_minutes: int | float | None, road_distance_km: float | None) -> dict[str, int]:
    """Single authoritative ETA calculation separating prep, travel, and dispatch buffer.

    Raises ValueError on missing/non-finite/bool inputs; clamps negatives to 0
    so ETA and components are guaranteed non-negative.
    """
    if prep_minutes is None or isinstance(prep_minutes, bool) or road_distance_km is None or isinstance(road_distance_km, bool):
        raise ValueError("prep_minutes and road_distance_km are required numbers.")
    prep_val = float(prep_minutes)
    dist_val = float(road_distance_km)
    if not math.isfinite(prep_val) or not math.isfinite(dist_val):
        raise ValueError("prep_minutes and road_distance_km must be finite.")

    safe_prep = max(0, int(round(prep_val)))
    safe_dist = max(0.0, dist_val)
    travel_minutes = max(MIN_TRAVEL_MINUTES, math.ceil(safe_dist / RIDER_SPEED_KM_PER_MIN))
    eta_minutes = safe_prep + travel_minutes + DISPATCH_BUFFER_MINUTES
    return {
        "prep_minutes": safe_prep,
        "travel_minutes": travel_minutes,
        "dispatch_buffer_minutes": DISPATCH_BUFFER_MINUTES,
        "eta_minutes": eta_minutes,
    }


def compute_eta_minutes(prep_minutes: int | float | None, road_distance_km: float | None) -> int:
    """Compute guaranteed non-negative delivery ETA = prep + travel + dispatch buffer."""
    return compute_eta_breakdown(prep_minutes, road_distance_km)["eta_minutes"]


def safe_eta_breakdown(prep_minutes: int | float | None, road_distance_km: float | None) -> dict[str, int] | None:
    """Null-safe wrapper returning None on missing or non-finite ETA inputs."""
    try:
        return compute_eta_breakdown(prep_minutes, road_distance_km)
    except (TypeError, ValueError):
        return None


def safe_eta_minutes(prep_minutes: int | float | None, road_distance_km: float | None) -> int | None:
    """Null-safe wrapper returning None on missing or non-finite ETA inputs."""
    bd = safe_eta_breakdown(prep_minutes, road_distance_km)
    return bd["eta_minutes"] if bd is not None else None
