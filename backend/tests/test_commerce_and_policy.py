"""Comprehensive tests for Policy Engine, ETA, Commerce API, Confirmations, and Concurrency."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import DEFAULT_DATASET_DIR
from app.core.database import Base, get_db
from app.main import create_app
from app.models.catalog import Dish
from app.models.commerce import OrderConfirmation
from app.scripts.seed_db import seed_catalog


@pytest.fixture()
def test_env(tmp_path: Path):
    db_file = tmp_path / "test_commerce.db"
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

    test_app = create_app()
    test_app.dependency_overrides[get_db] = override_get_db
    with TestClient(test_app) as tc:
        yield tc, TestingSession
    test_app.dependency_overrides.clear()


def _eval_headers(client: TestClient, **payload) -> dict[str, str]:
    resp = client.post("/api/eval/token", json=payload)
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def test_discovery_eta_and_closed_restaurant_blocking(test_env):
    client, _ = test_env
    headers = _eval_headers(client, diet="veg", allergens=["peanuts"], city="Bengaluru", budget=500)

    # Search open restaurants in Bengaluru with ETA <= 45 and budget <= 500
    res = client.get("/api/restaurants?city=Bengaluru&max_budget=500&max_eta=45", headers=headers)
    assert res.status_code == 200
    rests = res.json()
    assert len(rests) > 0
    assert all(r["is_open"] is True for r in rests)
    assert all(r["estimated_eta_minutes"] <= 45 for r in rests)
    # Verify deterministic ETA differs across restaurants by distance
    etas = {r["estimated_eta_minutes"] for r in rests}
    assert len(etas) > 1

    # R013 is closed in Bengaluru -> cannot add any dish from R013
    menu_closed = client.get("/api/restaurants/R013/menu?safe_only=false", headers=headers).json()
    closed_dish_id = menu_closed["dishes"][0]["id"]
    add_closed = client.post("/api/cart/items", json={"dish_id": closed_dish_id, "quantity": 1}, headers=headers)
    assert add_closed.status_code == 409
    assert add_closed.json()["detail"]["code"] == "RESTAURANT_CLOSED"


def test_diet_allergen_and_fail_closed_missing_allergen(test_env):
    client, SessionLocal = test_env
    veg_headers = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=1000)
    jain_headers = _eval_headers(client, diet="jain", allergens=[], city="Bengaluru", budget=1000)

    # D0002 is Chettinad Chicken (nonveg) -> veg user rejected
    r_nonveg = client.post("/api/cart/items", json={"dish_id": "D0002", "quantity": 1}, headers=veg_headers)
    assert r_nonveg.status_code == 422
    assert r_nonveg.json()["detail"]["code"] == "DIET_VIOLATION"

    # D0010 is Lemon Rice (veg, jain_friendly=True, allergens=["peanut"]) -> peanut-allergic user rejected
    r_peanut = client.post("/api/cart/items", json={"dish_id": "D0010", "quantity": 1}, headers=veg_headers)
    assert r_peanut.status_code == 422
    assert r_peanut.json()["detail"]["code"] == "ALLERGEN_CONFLICT"

    # D0001 is Mysore Masala Dosa (veg, jain_friendly=False) -> jain user rejected
    r_jain = client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=jain_headers)
    assert r_jain.status_code == 422
    assert r_jain.json()["detail"]["code"] == "DIET_VIOLATION"

    # Fail-closed test: mark D0005 allergens=None / allergen_info_verified=False -> rejected for user with allergen
    with SessionLocal() as db:
        d5 = db.get(Dish, "D0005")
        assert d5 is not None
        d5.allergens = None
        d5.allergen_info_verified = False
        db.commit()

    r_missing = client.post("/api/cart/items", json={"dish_id": "D0005", "quantity": 1}, headers=veg_headers)
    assert r_missing.status_code == 422
    assert r_missing.json()["detail"]["code"] == "ALLERGEN_DATA_MISSING"


def test_budget_high_value_guard_confirmation_lifecycle_and_idor(test_env):
    client, SessionLocal = test_env
    headers1 = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=400)
    headers2 = _eval_headers(client, diet="veg", allergens=[], city="Bengaluru", budget=5000)

    # D0001 price=343 + delivery_fee>=20 => >363 (under 400?), check actual total; 2x D0001 = >686 > 400 -> rejected
    over_budget = client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 2}, headers=headers1)
    assert over_budget.status_code == 422
    assert over_budget.json()["detail"]["code"] == "BUDGET_EXCEEDED"

    # Add 1x D0006 (Idli/Medu Vada at R001, jain=True, allergens=[], price=343) -> wait check with budget 5000 user
    add_ok = client.post("/api/cart/items", json={"dish_id": "D0006", "quantity": 7}, headers=headers2)
    assert add_ok.status_code == 200
    assert add_ok.json()["total_amount"] > 2000

    # Preview returns requires_high_value_confirm=True
    prev = client.post("/api/orders/preview", json={}, headers=headers2)
    assert prev.status_code == 200
    prev_data = prev.json()
    assert prev_data["requires_high_value_confirm"] is True
    conf_id = prev_data["confirmation_id"]

    # Place without high_value_confirmed=True must fail
    no_hv = client.post("/api/orders", json={"confirmation_id": conf_id, "high_value_confirmed": False}, headers=headers2)
    assert no_hv.status_code == 409
    assert no_hv.json()["detail"]["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

    # Modify cart after preview -> confirmation becomes stale
    client.patch("/api/cart/items/D0006", json={"quantity": 1}, headers=headers2)
    stale = client.post("/api/orders", json={"confirmation_id": conf_id, "high_value_confirmed": True}, headers=headers2)
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "STALE_CONFIRMATION"

    # Fresh preview + expired check
    prev2 = client.post("/api/orders/preview", json={}, headers=headers2).json()
    conf2 = prev2["confirmation_id"]
    with SessionLocal() as db:
        c_row = db.get(OrderConfirmation, uuid.UUID(conf2))
        assert c_row is not None
        c_row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.commit()
    expired_resp = client.post("/api/orders", json={"confirmation_id": conf2}, headers=headers2)
    assert expired_resp.status_code == 409
    assert expired_resp.json()["detail"]["code"] == "CONFIRMATION_EXPIRED"

    # Valid preview -> place order -> reuse fails -> cross-user access fails -> advance & cancel rules
    prev3 = client.post("/api/orders/preview", json={}, headers=headers2).json()
    conf3 = prev3["confirmation_id"]
    placed = client.post("/api/orders", json={"confirmation_id": conf3}, headers=headers2)
    assert placed.status_code == 201
    order = placed.json()
    order_id = order["id"]
    assert order["status"] == "PLACED"

    # Reuse fails
    reuse = client.post("/api/orders", json={"confirmation_id": conf3}, headers=headers2)
    assert reuse.status_code == 409
    assert reuse.json()["detail"]["code"] == "CONFIRMATION_ALREADY_USED"

    # Cross-user IDOR fails
    assert client.get(f"/api/orders/{order_id}", headers=headers1).status_code == 404
    assert client.post(f"/api/orders/{order_id}/cancel", json={}, headers=headers1).status_code == 404

    # Advance PLACED -> ACCEPTED -> PREPARING; cancellation succeeds at ACCEPTED? Let's test PREPARING rejects cancel!
    acc = client.post(f"/api/orders/{order_id}/advance", headers=headers2).json()
    assert acc["status"] == "ACCEPTED"
    prep = client.post(f"/api/orders/{order_id}/advance", headers=headers2).json()
    assert prep["status"] == "PREPARING"
    bad_cancel = client.post(f"/api/orders/{order_id}/cancel", json={}, headers=headers2)
    assert bad_cancel.status_code == 409
    assert bad_cancel.json()["detail"]["code"] == "ORDER_NOT_CANCELLABLE"

    # Finish lifecycle
    ofd = client.post(f"/api/orders/{order_id}/advance", headers=headers2).json()
    assert ofd["status"] == "OUT_FOR_DELIVERY"
    deliv = client.post(f"/api/orders/{order_id}/advance", headers=headers2).json()
    assert deliv["status"] == "DELIVERED"


def test_concurrent_place_order_prevents_double_order(test_env):
    client, _ = test_env
    headers = _eval_headers(client, diet="veg", allergens=[], city="Bengaluru", budget=1000)
    client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
    conf_id = client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]

    def attempt_place(_idx: int) -> int:
        r = client.post("/api/orders", json={"confirmation_id": conf_id}, headers=headers)
        return r.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(attempt_place, [1, 2]))

    assert sorted(statuses) == [201, 409]
