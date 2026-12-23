"""Database schema and reproducible dataset seeder verification tests."""

from pathlib import Path
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.core.config import DEFAULT_DATASET_DIR
from app.core.database import Base
from app.models.catalog import Dish, Restaurant
from app.scripts.seed_db import seed_catalog


def test_seed_catalog_exact_counts_and_idempotency(tmp_path: Path):
    db_file = tmp_path / "test_seed.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}", future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, future=True)

    with Session() as db:
        first = seed_catalog(db, DEFAULT_DATASET_DIR)
        assert first == {"restaurants": 120, "dishes": 3000}

        # Re-run to verify idempotency (must not duplicate rows or fail)
        second = seed_catalog(db, DEFAULT_DATASET_DIR)
        assert second == {"restaurants": 120, "dishes": 3000}

        # Exact ID preservation checks
        r1 = db.get(Restaurant, "R001")
        assert r1 is not None and r1.city == "Bengaluru"
        d1 = db.get(Dish, "D0001")
        assert d1 is not None and d1.restaurant_id == "R001"

        # Closed restaurants & spice_level 0..5 integrity
        closed_count = db.scalar(select(func.count()).select_from(Restaurant).where(Restaurant.is_open.is_(False)))
        assert closed_count == 9
        zero_spice = db.scalar(select(func.count()).select_from(Dish).where(Dish.spice_level == 0))
        assert zero_spice == 430
