"""Regression tests verifying all audit bug fixes and security hardening controls."""

from pathlib import Path
import uuid

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agent.constraints import ParsedConstraints, extract_constraints, merge_constraints
from app.agent.orchestrator import ModelFunctionCall, ModelTurnOutput, classify_gemini_error, run_agent_turn
from app.agent.tools import is_explicit_confirmation_message
from app.core.cities import is_supported_city, resolve_city
from app.core.config import DEFAULT_DATASET_DIR, Settings
from app.core.database import Base, get_db
from app.core.ratelimit import RateLimiterStore
from app.main import create_app
from app.schemas.auth import RegisterRequest
from app.scripts.seed_db import seed_catalog
from app.services.users import create_user_account


@pytest.fixture()
def reg_env(tmp_path: Path):
    db_file = tmp_path / "test_regressions.db"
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
    engine.dispose()


def test_constraint_extractor_not_too_spicy_multi_allergen_budget_and_vegan():
    c_mild = extract_constraints("I want something not too spicy")
    assert c_mild.max_spice == 2
    assert c_mild.min_spice is None

    c_allergens = extract_constraints("I am allergic to peanuts and dairy")
    assert c_allergens.extra_allergens == ["dairy", "peanut"]

    c_three = extract_constraints("avoid peanuts, soy, and shellfish under ₹400")
    assert c_three.extra_allergens == ["peanut", "shellfish", "soy"]
    assert c_three.max_budget == 400
    assert c_three.budget_strict is True

    c_sym = extract_constraints("find dosa for ₹250")
    assert c_sym.max_budget == 250
    assert c_sym.budget_strict is False

    c_above = extract_constraints("order above ₹2000 for the team")
    assert c_above.max_budget is None

    c_vegan = extract_constraints("I am vegan")
    assert c_vegan.veg_only is True
    assert "dairy" in c_vegan.extra_allergens

    # Merging carries forward prior turn constraints until overridden
    prior = ParsedConstraints.from_dict(
        {"max_budget": 300, "budget_strict": True, "max_eta": 30, "min_spice": 4}
    )
    merged_empty = merge_constraints(prior, extract_constraints("add the top one"))
    assert merged_empty.to_dict() == prior.to_dict()

    merged_override = merge_constraints(prior, extract_constraints("within ₹450"))
    assert merged_override.max_budget == 450
    assert merged_override.budget_strict is False
    assert merged_override.max_eta == 30
    assert merged_override.min_spice == 4


def test_confirmation_classifier_hedging_and_benign_phrases():
    assert is_explicit_confirmation_message("maybe confirm") is False
    assert is_explicit_confirmation_message("probably yes") is False
    assert is_explicit_confirmation_message("never confirm") is False
    assert is_explicit_confirmation_message("Yes, please confirm, that is the only thing I want") is True
    assert is_explicit_confirmation_message("Yes confirm, no more changes") is True


def test_city_strict_validation_and_email_validation():
    assert is_supported_city("Bengaluru") is True
    assert is_supported_city("Bangalore") is True
    assert is_supported_city("Kolkata") is False
    with pytest.raises(ValueError):
        resolve_city("Kolkata", strict=True)

    for bad_email in ("a@.", "@b.c", "bad..email@example.com", "a b@example.com"):
        with pytest.raises(ValidationError):
            RegisterRequest(email=bad_email, password="password123")
    ok = RegisterRequest(email="user+tag@example.co.in", password="password123")
    assert ok.email == "user+tag@example.co.in"


def test_classify_gemini_error_ignores_unrelated_numbers():
    code, retryable, _, _, _ = classify_gemini_error(RuntimeError("request trace id 401999 failed parsing 503"))
    assert code == "LLM_ERROR"
    assert retryable is False

    code_auth, retryable_auth, _, _, _ = classify_gemini_error(RuntimeError("HTTP 401 Unauthorized"))
    assert code_auth == "LLM_AUTH_ERROR"
    assert retryable_auth is False

    code_503, retryable_503, _, _, _ = classify_gemini_error(RuntimeError("503 Service Unavailable"))
    assert code_503 == "LLM_UNAVAILABLE"
    assert retryable_503 is True


def test_prod_rejects_wildcard_cors_and_ratelimiter_prunes():
    with pytest.raises(ValidationError):
        Settings(app_env="prod", jwt_secret_key="a" * 32, cors_origins="*")

    store = RateLimiterStore()
    for i in range(5):
        allowed, _ = store.allow(f"198.51.100.{i}", "/api/auth/login", 5, 60)
        assert allowed is True
    store.reset()
    allowed_after, _ = store.allow("198.51.100.0", "/api/auth/login", 5, 60)
    assert allowed_after is True


def test_cross_city_address_and_address_edit_invalidates_confirmation(reg_env):
    tc, _ = reg_env
    tok = tc.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000},
    ).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}

    mumbai_addr = tc.post(
        "/api/addresses",
        json={"label": "Mumbai Office", "street": "BKC", "city": "Mumbai", "is_default": False},
        headers=h,
    ).json()["id"]
    blr_addr = tc.post(
        "/api/addresses",
        json={"label": "BLR Home", "street": "Indiranagar", "city": "Bengaluru", "is_default": True},
        headers=h,
    ).json()["id"]

    # Add Bengaluru dish D2114 and try previewing with explicit Mumbai address -> 422 CROSS_CITY_DELIVERY
    assert tc.post("/api/cart/items", json={"dish_id": "D2114", "quantity": 1}, headers=h).status_code == 200
    cross = tc.post("/api/orders/preview", json={"address_id": mumbai_addr}, headers=h)
    assert cross.status_code == 422
    assert cross.json()["detail"]["code"] == "CROSS_CITY_DELIVERY"

    # Preview with valid Bengaluru address, then edit street (same fee tier!) -> 409 ADDRESS_CHANGED
    prev = tc.post("/api/orders/preview", json={"address_id": blr_addr}, headers=h).json()
    assert tc.put(f"/api/addresses/{blr_addr}", json={"street": "100 Feet Road"}, headers=h).status_code == 200
    place_after_edit = tc.post("/api/orders", json={"confirmation_id": prev["confirmation_id"]}, headers=h)
    assert place_after_edit.status_code == 409
    assert place_after_edit.json()["detail"]["code"] == "ADDRESS_CHANGED"

    # Implicit-default preview (address_id omitted) is invalidated if default address is deleted
    prev_default = tc.post("/api/orders/preview", json={}, headers=h).json()
    assert tc.delete(f"/api/addresses/{blr_addr}", headers=h).status_code == 204
    place_after_del = tc.post("/api/orders", json={"confirmation_id": prev_default["confirmation_id"]}, headers=h)
    assert place_after_del.status_code == 409
    assert place_after_del.json()["detail"]["code"] == "ADDRESS_CHANGED"


def test_eval_and_simulator_feature_flags_and_session_pagination(reg_env, monkeypatch):
    tc, _ = reg_env
    tok = tc.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru"}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}

    sess_resp = tc.get("/api/agent/sessions?limit=10&offset=0", headers=h)
    assert sess_resp.status_code == 200
    assert sess_resp.json() == []

    # Disabled eval_token_enabled -> 403 EVAL_DISABLED
    disabled_settings = Settings(eval_token_enabled=False, enable_order_simulator=False)
    monkeypatch.setattr("app.api.eval.get_settings", lambda: disabled_settings)
    monkeypatch.setattr("app.api.orders.get_settings", lambda: disabled_settings)
    assert tc.post("/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru"}).status_code == 403
    assert tc.post(f"/api/orders/{uuid.uuid4()}/advance", headers=h).status_code == 403


@pytest.mark.asyncio
async def test_agent_carries_constraints_across_turns_and_updates_diet_atomically(reg_env):
    _, SessionLocal = reg_env
    with SessionLocal() as db:
        user = create_user_account(
            db,
            email="carry@example.com",
            password="password123",
            full_name="Carry Tester",
            diet="veg",
            allergens=["peanut"],
            default_budget=500,
            default_city="Bengaluru",
        )

        async def turn1(_c, _s, _t):
            return ModelTurnOutput(text="Found D2114 (spicy, under ₹300, 22 min).", function_calls=[])

        r1 = await run_agent_turn(
            db,
            user,
            message="Find something spicy under ₹300 in 30 minutes",
            model_caller=turn1,
        )
        assert r1.active_constraints == {
            "max_budget": 300,
            "budget_strict": True,
            "max_eta": 30,
            "min_spice": 4,
        }

        # Turn 2 does NOT repeat constraints, but they must stay active and block mild D2109!
        step = {"n": 0}

        async def turn2(_c, _s, _t):
            step["n"] += 1
            if step["n"] == 1:
                return ModelTurnOutput(
                    text="",
                    function_calls=[ModelFunctionCall(name="add_to_cart", args={"dish_id": "D2109", "quantity": 1})],
                )
            return ModelTurnOutput(text="Blocked mild dish.", function_calls=[])

        r2 = await run_agent_turn(
            db,
            user,
            message="add that dish to cart",
            session_id=r1.session_id,
            model_caller=turn2,
        )
        assert r2.active_constraints["min_spice"] == 4
        assert r2.active_constraints["max_budget"] == 300
        assert any(t.tool_name == "add_to_cart" and t.status == "blocked" for t in r2.tool_traces)
