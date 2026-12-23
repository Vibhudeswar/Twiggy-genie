"""Authentication, profile, address isolation, and POST /api/eval/token tests."""

from datetime import timedelta
from pathlib import Path
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.core.security import create_access_token
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path):
    db_file = tmp_path / "test_auth.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    def override_get_db():
        with TestingSession() as db:
            yield db

    test_app = create_app()
    test_app.dependency_overrides[get_db] = override_get_db
    with TestClient(test_app) as tc:
        yield tc
    test_app.dependency_overrides.clear()


def test_register_login_and_me(client: TestClient):
    resp = client.post(
        "/api/auth/register",
        json={
            "email": "Alice@Example.com",
            "password": "strongpassword123",
            "full_name": "Alice",
            "diet": "veg",
            "allergens": ["peanuts", "dairy"],
            "default_budget": 450,
            "default_city": "Bengaluru",
        },
    )
    assert resp.status_code == 201
    token = resp.json()["access_token"]

    # Duplicate email rejected
    dup = client.post(
        "/api/auth/register",
        json={"email": "alice@example.com", "password": "strongpassword123"},
    )
    assert dup.status_code == 409

    # Login succeeds
    login_resp = client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "strongpassword123"},
    )
    assert login_resp.status_code == 200
    assert "access_token" in login_resp.json()

    # /me returns normalized allergens and default address
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    body = me.json()
    assert body["email"] == "alice@example.com"
    assert body["profile"]["allergens"] == ["dairy", "peanut"]
    assert body["profile"]["default_budget"] == 450
    assert len(body["addresses"]) == 1
    assert body["addresses"][0]["city"] == "Bengaluru"


def test_invalid_and_expired_tokens_rejected(client: TestClient):
    # Missing token
    assert client.get("/api/auth/me").status_code == 401
    # Malformed token
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer invalid.jwt.token"}).status_code == 401
    # Expired token
    expired = create_access_token(uuid.uuid4(), expires_delta=timedelta(seconds=-10))
    resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert resp.status_code == 401
    assert resp.json()["detail"]["code"] == "EXPIRED_TOKEN"


def test_eval_token_contract_and_cross_user_address_isolation(client: TestClient):
    eval_resp = client.post(
        "/api/eval/token",
        json={
            "diet": "veg",
            "allergens": ["peanuts"],
            "city": "Bengaluru",
            "budget": 500,
        },
    )
    assert eval_resp.status_code == 200
    token1 = eval_resp.json()["token"]
    assert isinstance(token1, str) and len(token1) > 20

    me1 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token1}"}).json()
    assert me1["is_eval_user"] is True
    assert me1["profile"]["diet"] == "veg"
    assert me1["profile"]["allergens"] == ["peanut"]  # normalized plural -> singular
    assert me1["profile"]["default_budget"] == 500
    assert me1["profile"]["default_city"] == "Bengaluru"
    addr1_id = me1["addresses"][0]["id"]

    # Second eval user cannot delete user 1's address
    token2 = client.post(
        "/api/eval/token",
        json={"diet": "jain", "allergens": [], "city": "Mumbai"},
    ).json()["token"]
    del_resp = client.delete(
        f"/api/addresses/{addr1_id}",
        headers={"Authorization": f"Bearer {token2}"},
    )
    assert del_resp.status_code == 404
