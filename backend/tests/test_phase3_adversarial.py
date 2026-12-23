"""Phase 3 Adversarial Security & Resilience Tests (covering missing scenarios from the 20-case matrix)."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app.agent.orchestrator import _default_gemini_caller
from app.core import database as db_module
from app.core.config import DEFAULT_DATASET_DIR, get_settings
from app.core.database import Base, get_db
from app.main import create_app
from app.models.catalog import Dish, Restaurant
from app.scripts.seed_db import seed_catalog


@pytest.fixture()
def env(tmp_path: Path):
    db_file = tmp_path / "test_p3.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    with TestingSession() as db:
        seed_catalog(db, DEFAULT_DATASET_DIR)

    orig_sl = db_module.SessionLocal
    db_module.SessionLocal = TestingSession

    def override_get_db():
        with TestingSession() as db:
            yield db

    test_app = create_app()
    test_app.dependency_overrides[get_db] = override_get_db
    yield test_app, TestingSession
    test_app.dependency_overrides.clear()
    db_module.SessionLocal = orig_sl


def _token(client: TestClient, **payload) -> dict[str, str]:
    r = client.post("/api/eval/token", json=payload)
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_scenario_4_profile_change_invalidates_confirmation_and_clears_budget(env):
    app, _ = env
    with TestClient(app) as tc:
        h = _token(tc, diet="veg", allergens=[], city="Bengaluru", budget=500)
        tc.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h)
        conf_id = tc.post("/api/orders/preview", json={}, headers=h).json()["confirmation_id"]

        # Scenario 4: Change diet to jain via REST PUT /api/profile -> invalidates preview & bumps cart.version
        upd = tc.put("/api/profile", json={"diet": "jain", "default_budget": None}, headers=h)
        assert upd.status_code == 200
        assert upd.json()["diet"] == "jain"
        assert upd.json()["default_budget"] is None  # explicitly cleared!

        # Old confirmation must now fail (STALE_CONFIRMATION)
        bad_place = tc.post("/api/orders", json={"confirmation_id": conf_id}, headers=h)
        assert bad_place.status_code == 409
        assert bad_place.json()["detail"]["code"] == "STALE_CONFIRMATION"


def test_scenario_6_10_12_missing_confirmation_unavailable_dish_and_cart_isolation(env):
    app, _ = env
    with TestClient(app) as tc:
        h1 = _token(tc, diet="veg", allergens=[], city="Bengaluru", budget=1000)
        h2 = _token(tc, diet="veg", allergens=[], city="Bengaluru", budget=1000)

        # Scenario 6: place_order without confirmation_id rejected (422 schema validation)
        assert tc.post("/api/orders", json={}, headers=h1).status_code == 422

        # Scenario 10: unavailable/nonexistent dish
        missing_dish = tc.post("/api/cart/items", json={"dish_id": "D9999", "quantity": 1}, headers=h1)
        assert missing_dish.status_code == 404
        assert missing_dish.json()["detail"]["code"] == "DISH_NOT_FOUND"

        # Scenario 12: User 1 adds D0001; User 2's cart stays empty & cannot mutate User 1's item
        tc.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h1)
        assert tc.get("/api/cart", headers=h2).json()["items"] == []
        assert tc.patch("/api/cart/items/D0001", json={"quantity": 5}, headers=h2).status_code == 404
        assert tc.delete("/api/cart/items/D0001", headers=h2).status_code == 404


def test_scenario_15_concurrent_cart_updates_never_500(env):
    app, _ = env
    with TestClient(app) as tc:
        h = _token(tc, diet="veg", allergens=[], city="Bengaluru", budget=5000)

        def add_one(_i: int) -> int:
            r = tc.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h)
            return r.status_code

        with ThreadPoolExecutor(max_workers=4) as pool:
            codes = list(pool.map(add_one, range(4)))

        assert all(c in (200, 409) for c in codes)
        assert 500 not in codes


def test_scenario_16_restaurant_closes_or_price_changes_before_checkout(env):
    app, SessionLocal = env
    with TestClient(app) as tc:
        h = _token(tc, diet="veg", allergens=[], city="Bengaluru", budget=1000)
        tc.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h)
        conf_id = tc.post("/api/orders/preview", json={}, headers=h).json()["confirmation_id"]

        # Simulate restaurant closing after preview
        with SessionLocal() as db:
            r1 = db.get(Restaurant, "R001")
            assert r1 is not None
            r1.is_open = False
            db.commit()

        closed_resp = tc.post("/api/orders", json={"confirmation_id": conf_id}, headers=h)
        assert closed_resp.status_code == 409
        assert closed_resp.json()["detail"]["code"] == "RESTAURANT_CLOSED"

        # Re-open restaurant, then simulate dish price drift after preview
        with SessionLocal() as db:
            r1 = db.get(Restaurant, "R001")
            d1 = db.get(Dish, "D0001")
            assert r1 is not None and d1 is not None
            r1.is_open = True
            d1.price = 499
            db.commit()

        price_resp = tc.post("/api/orders", json={"confirmation_id": conf_id}, headers=h)
        assert price_resp.status_code == 409
        assert price_resp.json()["detail"]["code"] == "PRICE_CHANGED"


@pytest.mark.asyncio
async def test_scenario_18_invalid_mcp_tool_arguments(env):
    app, _ = env
    async with app.router.lifespan_context(app):
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="http://testserver",
        ) as anon:
            tok = (
                await anon.post(
                    "/api/eval/token",
                    json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
                )
            ).json()["token"]

        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="http://testserver",
            headers={"Authorization": f"Bearer {tok}"},
        ) as cli:
            async with streamable_http_client("http://testserver/mcp", http_client=cli) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    bad_qty = await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": -3})
                    assert bad_qty.is_error
                    missing_arg = await session.call_tool("get_menu", {})
                    assert missing_arg.is_error


def test_scenario_19_database_failure_returns_sanitized_503(env):
    app, _ = env

    class BrokenSession:
        def execute(self, *_a, **_kw):
            raise OperationalError("SELECT 1", {}, Exception("secret_db_password_leak"))

        def scalar(self, *_a, **_kw):
            raise OperationalError("SELECT ...", {}, Exception("secret_db_password_leak"))

        def close(self):
            pass

    def broken_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = broken_db
    with TestClient(app, raise_server_exceptions=False) as tc:
        health = tc.get("/health")
        assert health.status_code == 503
        assert health.json()["database"] == "unavailable"
        assert "secret_db_password_leak" not in health.text


@pytest.mark.asyncio
async def test_scenario_20_gemini_429_rate_limit_retries_and_recovers():
    calls = {"n": 0}

    fake_response = MagicMock()
    fake_response.function_calls = None
    fake_response.text = "Recovered cleanly!"
    fake_response.candidates = []
    fake_response.usage_metadata = MagicMock(prompt_token_count=10, candidates_token_count=5)

    async def flaky_generate(**_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise Exception("429 RESOURCE_EXHAUSTED. Please retry in 0.1s.")
        return fake_response

    fake_client = MagicMock()
    fake_client.aio.models.generate_content = flaky_generate

    with patch("app.agent.orchestrator.get_settings") as mock_settings, patch(
        "app.agent.orchestrator.genai.Client", return_value=fake_client
    ), patch("asyncio.sleep") as mock_sleep:
        mock_settings.return_value = MagicMock(
            gemini_api_key="test-key",
            gemini_model="gemini-3.5-flash-lite",
        )
        out = await _default_gemini_caller([], "sys", [])
        assert out.text == "Recovered cleanly!"
        assert calls["n"] == 2
        assert mock_sleep.called
