"""City coordinate defaults derived from twiggy_genie_v1 restaurant centroids."""

CITY_CENTROIDS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.96801, 77.58710),
    "bangalore": (12.96801, 77.58710),
    "chennai": (13.06893, 80.27467),
    "delhi": (28.62248, 77.21457),
    "hyderabad": (17.38923, 78.48036),
    "mumbai": (19.05897, 72.87822),
    "pune": (18.51159, 73.87447),
}

CANONICAL_CITIES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "chennai": "Chennai",
    "delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "mumbai": "Mumbai",
    "pune": "Pune",
}


def is_supported_city(city: str) -> bool:
    """Return True if city matches one of the 6 supported dataset cities (or alias)."""
    return (city or "").strip().lower() in CANONICAL_CITIES


def resolve_city(city: str, *, strict: bool = False) -> tuple[str, float, float]:
    """Return canonical city name and default (lat, lng) centroid.

    When strict=True, raises ValueError for unsupported cities instead of falling back.
    """
    key = (city or "").strip().lower()
    if strict and key not in CANONICAL_CITIES:
        supported = ", ".join(sorted(set(CANONICAL_CITIES.values())))
        raise ValueError(f"Unsupported city '{city}'. Supported cities: {supported}.")
    canonical = CANONICAL_CITIES.get(key, city.strip() or "Bengaluru")
    lat, lng = CITY_CENTROIDS.get(key, CITY_CENTROIDS["bengaluru"])
    return canonical, lat, lng
