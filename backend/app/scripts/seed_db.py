"""Reproducible, idempotent dataset importer for twiggy_genie_v1 using batch upserts."""

import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.catalog import Dish, Restaurant


def _upsert_rows(db: Session, model, rows: list[dict]) -> None:
    """Execute dialect-native batch ON CONFLICT DO UPDATE upsert."""
    if not rows:
        return
    dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
    insert_fn = pg_insert if dialect == "postgresql" else sqlite_insert
    pk_col = "id"
    update_cols = [k for k in rows[0].keys() if k != pk_col]

    for start in range(0, len(rows), 500):
        chunk = rows[start : start + 500]
        stmt = insert_fn(model).values(chunk)
        set_mapping = {col: getattr(stmt.excluded, col) for col in update_cols}
        stmt = stmt.on_conflict_do_update(index_elements=[pk_col], set_=set_mapping)
        db.execute(stmt)


def seed_catalog(db: Session, dataset_dir: Path | None = None) -> dict[str, int]:
    """Load restaurants.json and dishes.json into the database idempotently.

    Preserves exact dataset IDs (R001..R120 and D0001..D3000) required by tests.
    """
    base = dataset_dir or get_settings().dataset_dir
    restaurants_path = base / "restaurants.json"
    dishes_path = base / "dishes.json"

    if not restaurants_path.exists() or not dishes_path.exists():
        raise FileNotFoundError(f"Dataset files not found in {base}")

    restaurants_raw = json.loads(restaurants_path.read_text(encoding="utf-8"))
    dishes_raw = json.loads(dishes_path.read_text(encoding="utf-8"))

    rest_rows = [
        {
            "id": r["id"],
            "name": r["name"],
            "city": r["city"],
            "cuisine": r["cuisine"],
            "description": r["description"],
            "lat": float(r["lat"]),
            "lng": float(r["lng"]),
            "rating": float(r["rating"]),
            "open_hours": r["open_hours"],
            "is_open": bool(r["is_open"]),
            "price_band": int(r["price_band"]),
        }
        for r in restaurants_raw
    ]
    _upsert_rows(db, Restaurant, rest_rows)

    dish_rows = [
        {
            "id": d["id"],
            "restaurant_id": d["restaurant_id"],
            "name": d["name"],
            "veg_type": d["veg_type"],
            "jain_friendly": bool(d["jain_friendly"]),
            "spice_level": int(d["spice_level"]),
            "allergens": list(d["allergens"]) if d.get("allergens") is not None else None,
            "allergen_info_verified": d.get("allergens") is not None,
            "price": int(d["price"]),
            "prep_minutes": int(d["prep_minutes"]),
            "rating": float(d["rating"]),
        }
        for d in dishes_raw
    ]
    _upsert_rows(db, Dish, dish_rows)
    db.commit()

    rest_count = db.scalar(select(func.count()).select_from(Restaurant)) or 0
    dish_count = db.scalar(select(func.count()).select_from(Dish)) or 0
    return {"restaurants": rest_count, "dishes": dish_count}


def main() -> None:
    """CLI entrypoint: uv run python -m app.scripts.seed_db"""
    with SessionLocal() as db:
        counts = seed_catalog(db)
        print(f"Seeded catalog successfully: {counts['restaurants']} restaurants, {counts['dishes']} dishes.")


if __name__ == "__main__":
    main()
