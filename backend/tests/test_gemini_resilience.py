"""Phase 9 Gemini error classification, bounded retry, and failure-safety tests (100% mocked, 0 quota)."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.agent.orchestrator import (
    MAX_GEMINI_ATTEMPTS,
    ModelFunctionCall,
    ModelTurnOutput,
    _default_gemini_caller,
    _parse_gemini_response,
    classify_gemini_error,
    run_agent_turn,
)
from app.core.config import DEFAULT_DATASET_DIR
from app.core.database import Base
from app.models.commerce import Order
from app.models.user import User
from app.scripts.seed_db import seed_catalog
from app.services import commerce
from app.services.policy import DomainPolicyError
from app.services.users import create_user_account


def _mock_settings():
    return MagicMock(
        gemini_api_key="SUPER_SECRET_GEMINI_KEY_VALUE",
        gemini_model="gemini-3.5-flash-lite",
    )


def _ok_response(text: str = "OK"):
    resp = MagicMock()
    resp.function_calls = None
    resp.text = text
    resp.candidates = []
    resp.usage_metadata = MagicMock(prompt_token_count=10, candidates_token_count=5)
    return resp


@pytest.mark.asyncio
async def test_daily_quota_exhaustion_fails_fast_without_sleeping():
    calls = {"n": 0}

    async def quota_err(**_kwargs):
        calls["n"] += 1
        raise Exception(
            "429 RESOURCE_EXHAUSTED. quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier "
            "retryDelay: '45449s' SUPER_SECRET_GEMINI_KEY_VALUE"
        )

    fake_client = MagicMock()
    fake_client.aio.models.generate_content = quota_err

    with patch("app.agent.orchestrator.get_settings", return_value=_mock_settings()), patch(
        "app.agent.orchestrator.genai.Client", return_value=fake_client
    ), patch("app.agent.orchestrator.asyncio.sleep") as mock_sleep:
        with pytest.raises(DomainPolicyError) as exc_info:
            await _default_gemini_caller([], "sys", [])

    assert exc_info.value.code == "QUOTA_EXHAUSTED"
    assert exc_info.value.status_code == 503
    assert calls["n"] == 1
    assert not mock_sleep.called
    assert "SUPER_SECRET_GEMINI_KEY_VALUE" not in exc_info.value.message
    assert "45449s" not in exc_info.value.message
    assert "cart and orders are safe" in exc_info.value.message.lower()


@pytest.mark.asyncio
async def test_billing_and_quota_config_error_fails_fast():
    code, retryable, _delay, msg, status = classify_gemini_error(
        Exception("403 Quota limit: 0 billing not enabled for project")
    )
    assert code == "LLM_AUTH_ERROR"  # 403 classified as non-retryable auth/permission error
    assert retryable is False

    calls = {"n": 0}

    async def billing_err(**_kwargs):
        calls["n"] += 1
        raise Exception("RESOURCE_EXHAUSTED: Billing account disabled; quota limit: 0")

    fake_client = MagicMock()
    fake_client.aio.models.generate_content = billing_err

    with patch("app.agent.orchestrator.get_settings", return_value=_mock_settings()), patch(
        "app.agent.orchestrator.genai.Client", return_value=fake_client
    ), patch("app.agent.orchestrator.asyncio.sleep") as mock_sleep:
        with pytest.raises(DomainPolicyError) as exc_info:
            await _default_gemini_caller([], "sys", [])

    assert exc_info.value.code == "QUOTA_CONFIG_ERROR"
    assert calls["n"] == 1
    assert not mock_sleep.called


@pytest.mark.asyncio
async def test_rpm_429_respects_bounded_retries_and_returns_rate_limited():
    calls = {"n": 0}

    async def always_rpm(**_kwargs):
        calls["n"] += 1
        raise Exception("429 RESOURCE_EXHAUSTED. Please retry in 1.5s.")

    fake_client = MagicMock()
    fake_client.aio.models.generate_content = always_rpm

    with patch("app.agent.orchestrator.get_settings", return_value=_mock_settings()), patch(
        "app.agent.orchestrator.genai.Client", return_value=fake_client
    ), patch("app.agent.orchestrator.asyncio.sleep") as mock_sleep:
        with pytest.raises(DomainPolicyError) as exc_info:
            await _default_gemini_caller([], "sys", [])

    assert exc_info.value.code == "RATE_LIMITED"
    assert exc_info.value.status_code == 429
    assert calls["n"] == MAX_GEMINI_ATTEMPTS
    assert mock_sleep.call_count == MAX_GEMINI_ATTEMPTS - 1
    # Ensure sleep respected bounded cap (<= 35s)
    for call in mock_sleep.call_args_list:
        assert call.args[0] <= 35.0


@pytest.mark.asyncio
async def test_retryable_5xx_recovers_with_backoff_and_exhausts_cleanly():
    calls = {"n": 0}

    async def transient_503(**_kwargs):
        calls["n"] += 1
        if calls["n"] < 2:
            raise Exception("503 UNAVAILABLE: upstream model overloaded")
        return _ok_response("Recovered from 503!")

    fake_client = MagicMock()
    fake_client.aio.models.generate_content = transient_503

    with patch("app.agent.orchestrator.get_settings", return_value=_mock_settings()), patch(
        "app.agent.orchestrator.genai.Client", return_value=fake_client
    ), patch("app.agent.orchestrator.asyncio.sleep") as mock_sleep:
        out = await _default_gemini_caller([], "sys", [])

    assert out.text == "Recovered from 503!"
    assert calls["n"] == 2
    assert mock_sleep.called


@pytest.mark.asyncio
async def test_invalid_api_credentials_fail_fast_without_leaking_key():
    calls = {"n": 0}

    async def bad_key(**_kwargs):
        calls["n"] += 1
        raise Exception("401 API_KEY_INVALID: SUPER_SECRET_GEMINI_KEY_VALUE")

    fake_client = MagicMock()
    fake_client.aio.models.generate_content = bad_key

    with patch("app.agent.orchestrator.get_settings", return_value=_mock_settings()), patch(
        "app.agent.orchestrator.genai.Client", return_value=fake_client
    ), patch("app.agent.orchestrator.asyncio.sleep") as mock_sleep:
        with pytest.raises(DomainPolicyError) as exc_info:
            await _default_gemini_caller([], "sys", [])

    assert exc_info.value.code == "LLM_AUTH_ERROR"
    assert calls["n"] == 1
    assert not mock_sleep.called
    assert "SUPER_SECRET_GEMINI_KEY_VALUE" not in exc_info.value.message


@pytest.mark.asyncio
async def test_network_timeout_retries_boundedly_and_returns_504():
    calls = {"n": 0}

    async def always_timeout(**_kwargs):
        calls["n"] += 1
        raise TimeoutError("Request timed out after 45s")

    fake_client = MagicMock()
    fake_client.aio.models.generate_content = always_timeout

    with patch("app.agent.orchestrator.get_settings", return_value=_mock_settings()), patch(
        "app.agent.orchestrator.genai.Client", return_value=fake_client
    ), patch("app.agent.orchestrator.asyncio.sleep") as mock_sleep:
        with pytest.raises(DomainPolicyError) as exc_info:
            await _default_gemini_caller([], "sys", [])

    assert exc_info.value.code == "LLM_TIMEOUT"
    assert exc_info.value.status_code == 504
    assert calls["n"] == MAX_GEMINI_ATTEMPTS
    assert mock_sleep.call_count == MAX_GEMINI_ATTEMPTS - 1


def test_malformed_model_response_raises_llm_bad_response():
    with pytest.raises(DomainPolicyError) as exc_none:
        _parse_gemini_response(None)
    assert exc_none.value.code == "LLM_BAD_RESPONSE"
    assert exc_none.value.status_code == 502

    bad_fc = MagicMock()
    bad_fc.name = "get_menu"
    bad_fc.args = "not-a-dict"
    bad_resp = MagicMock()
    bad_resp.function_calls = [bad_fc]
    with pytest.raises(DomainPolicyError) as exc_fc:
        _parse_gemini_response(bad_resp)
    assert exc_fc.value.code == "LLM_BAD_RESPONSE"


@pytest.mark.asyncio
async def test_cart_preserved_and_no_duplicate_order_across_provider_failure_and_retry(tmp_path: Path):
    db_file = tmp_path / "test_p9.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}", future=True)
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    with TestingSession() as db:
        seed_catalog(db, DEFAULT_DATASET_DIR)
        user = create_user_account(
            db,
            email="resilience@example.com",
            password="password123",
            full_name="Resilience User",
            diet="veg",
            allergens=[],
            default_budget=1000,
            default_city="Bengaluru",
        )
        # Seed cart with D0001 and create a pending preview via Turn 1
        s1 = {"n": 0}

        async def setup_turn(_c, _sys, _t):
            s1["n"] += 1
            if s1["n"] == 1:
                return ModelTurnOutput(text="", function_calls=[ModelFunctionCall(name="add_to_cart", args={"dish_id": "D0001", "quantity": 1})])
            if s1["n"] == 2:
                return ModelTurnOutput(text="", function_calls=[ModelFunctionCall(name="preview_order", args={})])
            return ModelTurnOutput(text="Preview ready. Confirm?", function_calls=[])

        r1 = await run_agent_turn(db, user, message="Add D0001 and preview", model_caller=setup_turn)
        assert r1.pending_confirmation is not None
        conf_id = str(r1.pending_confirmation.confirmation_id)

        # Simulated provider failure during confirmation turn -> NO order placed, cart stays intact
        async def failing_caller(_c, _sys, _t):
            raise DomainPolicyError(
                "LLM_UNAVAILABLE",
                "Genie AI is temporarily unavailable. Your cart and orders are safe—no order was placed. Please retry.",
                status_code=503,
            )

        with pytest.raises(DomainPolicyError) as exc_info:
            await run_agent_turn(
                db, user, message="Yes, confirm", session_id=r1.session_id, model_caller=failing_caller
            )
        assert exc_info.value.code == "LLM_UNAVAILABLE"

        cart_after_fail = commerce.view_cart(db, user)
        assert len(cart_after_fail.items) == 1
        assert cart_after_fail.items[0].dish_id == "D0001"
        assert db.scalars(select(Order).where(Order.user_id == user.id)).all() == []

        # Retry succeeds with EXACTLY 1 order
        s2 = {"n": 0}

        async def retry_confirm(_c, _sys, _t):
            s2["n"] += 1
            if s2["n"] == 1:
                return ModelTurnOutput(text="", function_calls=[ModelFunctionCall(name="place_order", args={"confirmation_id": conf_id})])
            return ModelTurnOutput(text="Order placed!", function_calls=[])

        r2 = await run_agent_turn(
            db, user, message="Yes, confirm", session_id=r1.session_id, model_caller=retry_confirm
        )
        assert r2.placed_order is not None
        all_orders = db.scalars(select(Order).where(Order.user_id == user.id)).all()
        assert len(all_orders) == 1

        # Second retry with same confirmation_id cannot duplicate the order!
        s3 = {"n": 0}

        async def dup_attempt(_c, _sys, _t):
            s3["n"] += 1
            if s3["n"] == 1:
                return ModelTurnOutput(text="", function_calls=[ModelFunctionCall(name="place_order", args={"confirmation_id": conf_id})])
            return ModelTurnOutput(text="Already placed.", function_calls=[])

        await run_agent_turn(
            db, user, message="Yes, confirm", session_id=r1.session_id, model_caller=dup_attempt
        )
        assert len(db.scalars(select(Order).where(Order.user_id == user.id)).all()) == 1
