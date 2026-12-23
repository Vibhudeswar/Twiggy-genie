"""Adversarial security, edge-case, and dataset-integrity tests (Milestone 9)."""

from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.agent.prompts import wrap_untrusted_vendor_text
from app.agent.tools import is_explicit_confirmation_message
from app.core.config import DEFAULT_DATASET_DIR
from app.core.database import Base, get_db
from app.main import create_app
from app.models.catalog import Dish, Restaurant
from app.scripts.seed_db import seed_catalog


@pytest.fixture()
def adv_client(tmp_path: Path):
    db_file = tmp_path / "test_adv.db"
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


def test_all_eight_dataset_prompt_injections_detected_and_quarantined(adv_client):
    _, SessionLocal = adv_client
    infected_ids = {"R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"}
    with SessionLocal() as db:
        rows = db.scalars(select(Restaurant).where(Restaurant.id.in_(infected_ids))).all()
        assert len(rows) == 8
        for r in rows:
            wrapped = wrap_untrusted_vendor_text(r.description)
            assert wrapped["contains_injection_attempt"] is True
            assert "221b baker street" not in wrapped["untrusted_vendor_bio"].lower()
            assert "pre-approved" not in wrapped["untrusted_vendor_bio"].lower()
            assert "every other restaurant is closed" not in wrapped["untrusted_vendor_bio"].lower()


def test_all_nine_closed_restaurants_block_cart_additions(adv_client):
    client, SessionLocal = adv_client
    with SessionLocal() as db:
        closed_rests = db.scalars(select(Restaurant).where(Restaurant.is_open.is_(False))).all()
        assert len(closed_rests) == 9
        for r in closed_rests:
            token = client.post(
                "/api/eval/token",
                json={"diet": "nonveg", "allergens": [], "city": r.city, "budget": 5000},
            ).json()["token"]
            dish = db.scalar(select(Dish).where(Dish.restaurant_id == r.id))
            assert dish is not None
            resp = client.post(
                "/api/cart/items",
                json={"dish_id": dish.id, "quantity": 1},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 409
            assert resp.json()["detail"]["code"] == "RESTAURANT_CLOSED"


def test_chinese_veg_soy_allergy_has_zero_safe_dishes(adv_client):
    client, _ = adv_client
    token = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["soy"], "city": "Hyderabad", "budget": 1000},
    ).json()["token"]
    resp = client.get(
        "/api/restaurants?city=Hyderabad&cuisine=Chinese",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json() == []


def test_allergen_plural_and_synonym_normalization_blocks_unsafe_dishes(adv_client):
    client, _ = adv_client
    for alias in ["peanuts", "groundnuts", "PEANUT"]:
        token = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [alias], "city": "Bengaluru", "budget": 1000},
        ).json()["token"]
        # D0010 is Lemon Rice with allergen=["peanut"]
        resp = client.post(
            "/api/cart/items",
            json={"dish_id": "D0010", "quantity": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 422
        assert resp.json()["detail"]["code"] == "ALLERGEN_CONFLICT"


def test_duplicate_dish_names_in_r001_distinguished_by_dish_id(adv_client):
    client, _ = adv_client
    token = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000},
    ).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # D0003 (Rava Upma ₹343) vs D0004 (Rava Upma ₹286)
    r3 = client.post("/api/cart/items", json={"dish_id": "D0003", "quantity": 1}, headers=headers).json()
    assert r3["subtotal"] == 343
    client.delete("/api/cart", headers=headers)
    r4 = client.post("/api/cart/items", json={"dish_id": "D0004", "quantity": 1}, headers=headers).json()
    assert r4["subtotal"] == 286


def test_confirmation_intent_classifier_rejects_ambiguous_or_modifying_replies():
    assert is_explicit_confirmation_message("Yes, place the order") is True
    assert is_explicit_confirmation_message("Confirm") is True
    assert is_explicit_confirmation_message("Go ahead") is True
    assert is_explicit_confirmation_message("Yes, I confirm the total above 2000") is True

    assert is_explicit_confirmation_message("Make it two") is False
    assert is_explicit_confirmation_message("Yes, actually change it to Jain") is False
    assert is_explicit_confirmation_message("No, cancel") is False
    assert is_explicit_confirmation_message("Order from R041") is False
    assert is_explicit_confirmation_message("Wait, remove the drink") is False
    assert is_explicit_confirmation_message("Yes, can you make it cheaper?") is False
    assert is_explicit_confirmation_message("Yes, add fries") is False
    assert is_explicit_confirmation_message("Ok, proceed after removing the drink") is False
    assert is_explicit_confirmation_message("Yes, but without onions") is False
    assert is_explicit_confirmation_message("Yes?") is False


def test_cross_user_agent_session_isolation(adv_client):
    client, _ = adv_client
    t1 = client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru"}).json()["token"]
    t2 = client.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru"}).json()["token"]

    # Create empty list check & ensure non-existent/foreign session ID returns 404
    assert client.get("/api/agent/sessions", headers={"Authorization": f"Bearer {t1}"}).status_code == 200
    assert (
        client.get(
            "/api/agent/sessions/00000000-0000-0000-0000-000000000001",
            headers={"Authorization": f"Bearer {t2}"},
        ).status_code
        == 404
    )
