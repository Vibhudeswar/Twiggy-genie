"""Phase 4 Security Hardening Tests: prod secret guard, headers, rate limiting, SQL injection."""

from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import DEFAULT_DATASET_DIR, Settings
from app.core.database import Base, get_db
from app.core.ratelimit import rate_limit_store
from app.main import create_app
from app.scripts.seed_db import seed_catalog


@pytest.fixture()
def sec_client(tmp_path: Path):
    rate_limit_store.reset()
    db_file = tmp_path / "test_sec.db"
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
        yield tc
    app.dependency_overrides.clear()
    rate_limit_store.reset()


def test_prod_rejects_placeholder_and_short_jwt_secret():
    with pytest.raises(ValidationError):
        Settings(app_env="prod", jwt_secret_key="CHANGE_ME_DEV_ONLY_SECRET_KEY_AT_LEAST_32_CHARS")
    with pytest.raises(ValidationError):
        Settings(app_env="prod", jwt_secret_key="too_short")
    ok = Settings(app_env="prod", jwt_secret_key="a" * 32)
    assert ok.app_env == "prod"


def test_security_headers_and_sql_injection_safety(sec_client: TestClient):
    h_resp = sec_client.get("/health")
    assert h_resp.status_code == 200
    assert h_resp.headers.get("x-content-type-options") == "nosniff"
    assert h_resp.headers.get("x-frame-options") == "DENY"
    assert h_resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert h_resp.headers.get("content-security-policy") == "default-src 'none'; frame-ancestors 'none'"

    # Swagger /docs must not be blocked by restrictive JSON CSP header
    docs_resp = sec_client.get("/docs")
    assert docs_resp.status_code == 200
    assert "content-security-policy" not in docs_resp.headers

    # Unauthenticated /mcp 401 responses must also carry security headers
    mcp_resp = sec_client.get("/mcp")
    assert mcp_resp.status_code == 401
    assert mcp_resp.headers.get("x-content-type-options") == "nosniff"
    assert mcp_resp.headers.get("x-frame-options") == "DENY"
    assert mcp_resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert mcp_resp.headers.get("content-security-policy") == "default-src 'none'; frame-ancestors 'none'"

    tok = sec_client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    ).json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}

    sqli = "' OR '1'='1; DROP TABLE restaurants; --"
    r = sec_client.get("/api/restaurants", params={"city": "Bengaluru", "query": sqli}, headers=headers)
    assert r.status_code == 200
    assert r.json() == []
    # Confirm table was untouched
    r_ok = sec_client.get("/api/restaurants", params={"city": "Bengaluru"}, headers=headers)
    assert len(r_ok.json()) > 0


def test_rate_limiter_returns_429_when_exceeded(sec_client: TestClient):
    # /api/auth/login allows 30 req / 60s per IP
    codes = [
        sec_client.post(
            "/api/auth/login",
            json={"email": "nobody@example.com", "password": "wrongpassword"},
        ).status_code
        for _ in range(32)
    ]
    assert 429 in codes


def test_rate_limiter_uses_rightmost_xff_to_resist_spoofing(sec_client: TestClient):
    # Rotating spoofed leftmost X-Forwarded-For with same rightmost proxy hop must still hit 429
    codes = [
        sec_client.post(
            "/api/auth/login",
            json={"email": "nobody@example.com", "password": "wrongpassword"},
            headers={"X-Forwarded-For": f"10.0.0.{i}, 203.0.113.99"},
        ).status_code
        for i in range(32)
    ]
    assert 429 in codes


def test_sec01_delivery_fee_drift_between_preview_and_place_order(sec_client: TestClient):
    tok = sec_client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 1000},
    ).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}

    sec_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h)
    prev = sec_client.post("/api/orders/preview", json={}, headers=h).json()
    conf_id = prev["confirmation_id"]

    # Add a new default address right next to R001 changing distance tier & delivery fee (₹45 -> ₹20)
    sec_client.post(
        "/api/addresses",
        json={
            "label": "Near R001",
            "city": "Bengaluru",
            "street": "Adjacent Street",
            "lat": 13.04221,
            "lng": 77.61355,
            "is_default": True,
        },
        headers=h,
    )

    resp = sec_client.post("/api/orders", json={"confirmation_id": conf_id}, headers=h)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "PRICE_CHANGED"


def test_sec04_bcrypt_over_72_bytes_returns_clean_422(sec_client: TestClient):
    long_pw = "a" * 100
    r = sec_client.post(
        "/api/auth/register",
        json={"email": "longpw@example.com", "password": long_pw},
    )
    assert r.status_code == 422


def test_sec02_agent_blocks_mismatched_confirmation_id():
    import uuid
    from app.agent.tools import AgentExecutionState, execute_agent_tool
    from app.models.agent import AgentSession
    from app.models.user import User, UserProfile

    fake_user = User(id=uuid.uuid4(), email="u@example.com", password_hash="x")
    fake_user.profile = UserProfile(user_id=fake_user.id, diet="veg", allergens=[], default_city="Bengaluru")
    fake_session = AgentSession(id=uuid.uuid4(), user_id=fake_user.id, pending_confirmation_id=uuid.uuid4())
    state = AgentExecutionState(
        user=fake_user,
        session=fake_session,
        user_message="Yes, confirm and place the order",
        prior_pending_confirmation_id=fake_session.pending_confirmation_id,
    )
    # Try passing a DIFFERENT confirmation UUID than the active preview shown
    res = execute_agent_tool(None, state, "place_order", {"confirmation_id": str(uuid.uuid4())})  # type: ignore[arg-type]
    assert res["error"] == "CONFIRMATION_MISMATCH"
    assert state.traces[-1].status == "blocked"

