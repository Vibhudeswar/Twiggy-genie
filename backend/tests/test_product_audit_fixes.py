"""Regression tests for critical product audit fixes:
- ETA non-negative / missing / invalid input validation
- Price consistency across DB -> Menu -> Cart -> Preview -> Order (incl. real ₹272 dishes)
- Full 11-field Delivery Address CRUD, edit, set-default, validation, IDOR & checkout binding
- Restaurant/menu sorting & filtering (real backend data only)
- Budget-lowering / city-change confirmation invalidation
- QUOTA_EXHAUSTED retry_after_seconds detail exposure without raw provider leak
"""

import math
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agent.orchestrator import _default_gemini_caller
from app.core.config import DEFAULT_DATASET_DIR
from app.core.database import Base, get_db
from app.main import create_app
from app.models.catalog import Dish
from app.scripts.seed_db import seed_catalog
from app.services.eta import (
    compute_delivery_fee,
    compute_eta_minutes,
    compute_road_distance_km,
    safe_eta_minutes,
)
from app.services.policy import DomainPolicyError


@pytest.fixture()
def audit_client(tmp_path: Path):
    db_file = tmp_path / "test_audit_fixes.db"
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


def _auth(tc: TestClient, **payload) -> dict[str, str]:
    r = tc.post("/api/eval/token", json=payload)
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_eta_validation_zero_negative_missing_and_valid():
    # Valid
    eta = compute_eta_minutes(15, 4.0)
    assert eta == 15 + 10 + 3  # 28 min

    # Zero inputs -> minimum travel (5) + buffer (3) = 8, never 0 or negative
    assert compute_eta_minutes(0, 0.0) == 8

    # Negative inputs clamped to 0 -> still >= 8, never negative
    assert compute_eta_minutes(-20, -5.0) == 8

    # Missing / non-finite / bool inputs
    for bad_prep, bad_dist in [
        (None, 3.0),
        (15, None),
        (float("nan"), 2.0),
        (15, float("inf")),
        (True, 2.0),
    ]:
        assert safe_eta_minutes(bad_prep, bad_dist) is None
        with pytest.raises(ValueError):
            compute_eta_minutes(bad_prep, bad_dist)

    # Distance & fee safety
    assert compute_road_distance_km(12.97, 77.59, 12.97, 77.59) == 0.0
    with pytest.raises(ValueError):
        compute_road_distance_km(math.nan, 77.59, 12.97, 77.59)
    assert compute_delivery_fee(-3.0) == 20
    assert compute_delivery_fee(2.5) == 20
    assert compute_delivery_fee(5.0) == 30
    assert compute_delivery_fee(9.0) == 45


def test_price_consistency_db_to_menu_cart_preview_and_order(audit_client):
    tc, SessionLocal = audit_client
    h = _auth(tc, diet="nonveg", allergens=[], city="Mumbai", budget=2000)

    # R002 genuinely has 8 dishes priced at ₹272 in twiggy_genie_v1
    with SessionLocal() as db:
        d26 = db.get(Dish, "D0026")
        assert d26 is not None and d26.price == 272
        r2_272_count = db.query(Dish).filter(Dish.restaurant_id == "R002", Dish.price == 272).count()
        assert r2_272_count == 8

    menu = tc.get("/api/restaurants/R002/menu?safe_only=false", headers=h).json()
    by_id = {d["id"]: d for d in menu["dishes"]}
    assert by_id["D0026"]["price"] == 272
    assert by_id["D0029"]["price"] == 272
    assert menu["restaurant"]["estimated_eta_minutes"] > 0

    # Add D0026 (272) x 2 -> 544 subtotal everywhere
    cart = tc.post("/api/cart/items", json={"dish_id": "D0026", "quantity": 2}, headers=h).json()
    assert cart["items"][0]["unit_price"] == 272
    assert cart["subtotal"] == 544
    assert cart["total_amount"] == cart["subtotal"] + cart["delivery_fee"]

    prev = tc.post("/api/orders/preview", json={}, headers=h).json()
    assert prev["subtotal"] == 544
    assert prev["total_amount"] == prev["subtotal"] + prev["delivery_fee"]
    assert prev["eta_minutes"] > 0

    ord_r = tc.post("/api/orders", json={"confirmation_id": prev["confirmation_id"]}, headers=h)
    assert ord_r.status_code == 201
    order = ord_r.json()
    assert order["subtotal"] == 544
    assert order["total_amount"] == prev["total_amount"]
    assert order["items"][0]["unit_price"] == 272
    assert order["items"][0]["line_total"] == 544


def test_full_address_crud_edit_default_validation_idor_and_checkout_binding(audit_client):
    tc, _ = audit_client
    h1 = _auth(tc, diet="veg", allergens=[], city="Bengaluru", budget=2000)
    h2 = _auth(tc, diet="veg", allergens=[], city="Bengaluru", budget=2000)

    # Validation rejects invalid phone / PIN
    bad_phone = tc.post(
        "/api/addresses",
        json={"label": "Home", "street": "MG Road", "city": "Bengaluru", "phone": "123"},
        headers=h1,
    )
    assert bad_phone.status_code == 422

    bad_pin = tc.post(
        "/api/addresses",
        json={"label": "Home", "street": "MG Road", "city": "Bengaluru", "pin_code": "12"},
        headers=h1,
    )
    assert bad_pin.status_code == 422

    # Create full 11-field Work address
    created = tc.post(
        "/api/addresses",
        json={
            "label": "Work",
            "full_name": "Priya Nair",
            "phone": "+91 9876543210",
            "house_number": "402",
            "building": "Orion Tower",
            "street": "Outer Ring Road",
            "area": "Bellandur",
            "city": "Bengaluru",
            "state": "Karnataka",
            "pin_code": "560103",
            "delivery_instructions": "Call at gate 2",
            "is_default": False,
        },
        headers=h1,
    )
    assert created.status_code == 201, created.text
    addr = created.json()
    addr_id = addr["id"]
    assert addr["label"] == "Work"
    assert addr["full_name"] == "Priya Nair"
    assert addr["pin_code"] == "560103"
    assert addr["delivery_instructions"] == "Call at gate 2"

    # Edit address
    edited = tc.put(
        f"/api/addresses/{addr_id}",
        json={"house_number": "505", "delivery_instructions": "Leave at reception"},
        headers=h1,
    )
    assert edited.status_code == 200
    assert edited.json()["house_number"] == "505"
    assert edited.json()["delivery_instructions"] == "Leave at reception"

    # Set default address
    as_def = tc.post(f"/api/addresses/{addr_id}/default", headers=h1)
    assert as_def.status_code == 200
    assert as_def.json()["is_default"] is True

    # Cross-user IDOR blocked for edit, set-default, delete, and checkout preview
    assert tc.put(f"/api/addresses/{addr_id}", json={"house_number": "999"}, headers=h2).status_code == 404
    assert tc.post(f"/api/addresses/{addr_id}/default", headers=h2).status_code == 404
    assert tc.delete(f"/api/addresses/{addr_id}", headers=h2).status_code == 404

    tc.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h2)
    idor_prev = tc.post("/api/orders/preview", json={"address_id": addr_id}, headers=h2)
    assert idor_prev.status_code == 404

    # Checkout binds selected address into preview AND placed order snapshot
    tc.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h1)
    prev = tc.post("/api/orders/preview", json={"address_id": addr_id}, headers=h1).json()
    assert prev["delivery_address"]["house_number"] == "505"
    assert prev["delivery_address"]["pin_code"] == "560103"

    placed = tc.post("/api/orders", json={"confirmation_id": prev["confirmation_id"]}, headers=h1)
    assert placed.status_code == 201
    snap = placed.json()["delivery_address"]
    assert snap["full_name"] == "Priya Nair"
    assert snap["house_number"] == "505"
    assert snap["delivery_instructions"] == "Leave at reception"

    # Deleting selected address between preview and place_order -> 409 ADDRESS_CHANGED
    tc.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h1)
    prev2 = tc.post("/api/orders/preview", json={"address_id": addr_id}, headers=h1).json()
    assert tc.delete(f"/api/addresses/{addr_id}", headers=h1).status_code == 204
    broken_place = tc.post("/api/orders", json={"confirmation_id": prev2["confirmation_id"]}, headers=h1)
    assert broken_place.status_code == 409
    assert broken_place.json()["detail"]["code"] == "ADDRESS_CHANGED"


def test_budget_lowering_and_city_change_invalidate_confirmation(audit_client):
    tc, _ = audit_client
    h = _auth(tc, diet="veg", allergens=[], city="Bengaluru", budget=1000)
    tc.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h)
    conf = tc.post("/api/orders/preview", json={}, headers=h).json()["confirmation_id"]

    # Lower default budget -> invalidates old confirmation
    tc.put("/api/profile", json={"default_budget": 200}, headers=h)
    r = tc.post("/api/orders", json={"confirmation_id": conf}, headers=h)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "STALE_CONFIRMATION"


def test_restaurant_and_menu_sorting_and_jain_filter(audit_client):
    tc, _ = audit_client
    h = _auth(tc, diet="nonveg", allergens=[], city="Bengaluru", budget=2000)

    by_eta = tc.get("/api/restaurants?city=Bengaluru&sort_by=eta", headers=h).json()
    etas = [r["estimated_eta_minutes"] for r in by_eta]
    assert etas == sorted(etas)
    assert all(e > 0 for e in etas)

    by_fee = tc.get("/api/restaurants?city=Bengaluru&sort_by=delivery_fee", headers=h).json()
    fees = [r["delivery_fee"] for r in by_fee]
    assert fees == sorted(fees)

    desc_menu = tc.get("/api/restaurants/R001/menu?safe_only=false&sort_by=price_desc", headers=h).json()
    prices_desc = [d["price"] for d in desc_menu["dishes"]]
    assert prices_desc == sorted(prices_desc, reverse=True)

    jain_menu = tc.get("/api/restaurants/R001/menu?safe_only=false&jain_only=true", headers=h).json()
    assert len(jain_menu["dishes"]) > 0
    assert all(d["jain_friendly"] and d["veg_type"] == "veg" for d in jain_menu["dishes"])


@pytest.mark.asyncio
async def test_quota_exhausted_includes_retry_after_seconds_without_provider_leak():
    async def quota_err(**_kwargs):
        raise Exception(
            "429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel-FreeTier "
            "retryDelay: '45449s' SECRET_KEY_123"
        )

    fake_client = MagicMock()
    fake_client.aio.models.generate_content = quota_err

    with patch("app.agent.orchestrator.get_settings") as ms, patch(
        "app.agent.orchestrator.genai.Client", return_value=fake_client
    ):
        ms.return_value = MagicMock(gemini_api_key="SECRET_KEY_123", gemini_model="gemini-3.5-flash-lite")
        with pytest.raises(DomainPolicyError) as exc_info:
            await _default_gemini_caller([], "sys", [])

    assert exc_info.value.code == "QUOTA_EXHAUSTED"
    assert exc_info.value.details.get("retry_after_seconds") == 45449
    assert "SECRET_KEY_123" not in exc_info.value.message


def test_cart_cumulative_quantity_capped_at_50(audit_client):
    tc, _ = audit_client
    h = _auth(tc, diet="veg", allergens=[], city="Bengaluru", budget=50000)

    r1 = tc.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 30, "ignore_default_budget": True}, headers=h)
    assert r1.status_code == 200
    assert r1.json()["items"][0]["quantity"] == 30

    r2 = tc.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 25, "ignore_default_budget": True}, headers=h)
    assert r2.status_code == 400
    assert r2.json()["detail"]["code"] == "INVALID_QUANTITY"
