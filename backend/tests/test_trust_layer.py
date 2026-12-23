"""Phase 5 Genie Trust Layer deterministic validation tests."""

from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import DEFAULT_DATASET_DIR
from app.core.database import Base, get_db
from app.main import create_app
from app.models.catalog import Dish
from app.scripts.seed_db import seed_catalog


@pytest.fixture()
def trust_env(tmp_path: Path):
    db_file = tmp_path / "test_trust.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with TestingSession() as db:
        seed_catalog(db, DEFAULT_DATASET_DIR)

    def override_get_db():
        with TestingSession() as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc, TestingSession
    app.dependency_overrides.clear()


def test_trust_layer_pass_fail_and_unknown_states(trust_env):
    tc, SessionLocal = trust_env

    # User with veg + peanut + budget=400 in Bengaluru
    tok = tc.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 400},
    ).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}

    # Mutate D0005 to missing/unverified allergen info -> must report UNKNOWN (never PASS!)
    with SessionLocal() as db:
        d5 = db.get(Dish, "D0005")
        assert d5 is not None
        d5.allergens = None
        d5.allergen_info_verified = False
        db.commit()

    menu = tc.get("/api/restaurants/R001/menu?safe_only=false", headers=h).json()
    by_id = {d["id"]: d for d in menu["dishes"]}

    # D0001 (veg, no allergens, ₹343 + fee <= 400, R001 open) -> PASS
    assert by_id["D0001"]["trust"]["dietary"] == "PASS"
    assert by_id["D0001"]["trust"]["allergen"] == "PASS"
    assert by_id["D0001"]["trust"]["availability"] == "PASS"
    assert by_id["D0001"]["trust"]["estimated_eta_minutes"] > 0
    assert by_id["D0001"]["trust"]["recommendation_reason"]

    # D0002 (nonveg chicken) -> dietary FAIL
    assert by_id["D0002"]["trust"]["dietary"] == "FAIL"
    assert by_id["D0002"]["trust"]["overall_status"] == "FAIL"

    # D0010 (peanut allergen) -> allergen FAIL
    assert by_id["D0010"]["trust"]["allergen"] == "FAIL"
    assert by_id["D0010"]["trust"]["overall_status"] == "FAIL"

    # D0005 (unverified/null allergens) -> allergen UNKNOWN, NEVER PASS!
    assert by_id["D0005"]["trust"]["allergen"] == "UNKNOWN"
    assert by_id["D0005"]["trust"]["overall_status"] in ("UNKNOWN", "FAIL")

    # Closed restaurant R013 -> availability & dish_availability FAIL
    closed_menu = tc.get("/api/restaurants/R013/menu?safe_only=false", headers=h).json()
    assert closed_menu["dishes"][0]["trust"]["availability"] == "FAIL"
    assert closed_menu["dishes"][0]["trust"]["dish_availability"] == "FAIL"
    assert closed_menu["dishes"][0]["trust"]["overall_status"] == "FAIL"

    # Open restaurant R001 D0001 -> dish_availability PASS and 6 detailed checks returned
    assert by_id["D0001"]["trust"]["dish_availability"] == "PASS"
    check_keys = {c["key"] for c in by_id["D0001"]["trust"]["checks"]}
    assert check_keys == {"dietary", "allergen", "budget", "availability", "dish_availability", "eta"}

    # Fallback city-center ETA -> eta_status UNKNOWN (never fake PASS without explicit address)
    tok_mumbai = tc.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Mumbai", "budget": 1000},
    ).json()["token"]
    menu_fallback = tc.get("/api/restaurants/R001/menu?safe_only=true", headers={"Authorization": f"Bearer {tok_mumbai}"}).json()
    assert menu_fallback["dishes"][0]["trust"]["eta_status"] == "UNKNOWN"

    # User with NO budget set -> budget UNKNOWN (never PASS!)
    tok_nobudget = tc.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru"},
    ).json()["token"]
    menu_nb = tc.get("/api/restaurants/R001/menu?safe_only=true", headers={"Authorization": f"Bearer {tok_nobudget}"}).json()
    assert menu_nb["dishes"][0]["trust"]["budget"] == "UNKNOWN"
