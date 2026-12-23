"""Regression tests for critical bug fixes:
- Natural-language constraint extraction & strict enforcement (spicy under ₹300 in 30 min)
- Trust Layer FAIL and UNKNOWN blocking on BOTH preview_order and place_order
- Budget boundary tests (strict '<' vs inclusive '<=', request budget vs profile default budget)
- Cart / recommendation consistency & items_snapshot mismatch detection
- ETA breakdown consistency across search, menu, trust, cart, preview, and order
- Per-turn tool read-cache & timing telemetry
- Address deletion default auto-promotion & preview invalidation
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.agent.constraints import extract_constraints
from app.agent.orchestrator import ModelFunctionCall, ModelTurnOutput, run_agent_turn
from app.agent.tools import AgentExecutionState, execute_agent_tool
from app.core.config import DEFAULT_DATASET_DIR
from app.core.database import Base, get_db
from app.main import create_app
from app.models.agent import AgentSession
from app.models.catalog import Dish, Restaurant
from app.models.commerce import Cart, CartItem, OrderConfirmation
from app.models.user import User
from app.scripts.seed_db import seed_catalog
from app.services.eta import compute_eta_breakdown, safe_eta_breakdown
from app.services.users import create_user_account


@pytest.fixture()
def fix_env(tmp_path: Path):
    db_file = tmp_path / "test_critical_fixes.db"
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


def test_natural_language_constraint_extractor():
    c1 = extract_constraints("Order something spicy under ₹300 that arrives in 30 minutes")
    assert c1.max_budget == 300
    assert c1.budget_strict is True
    assert c1.max_eta == 30
    assert c1.min_spice == 4
    assert c1.max_spice is None

    c2 = extract_constraints("Extra spicy Jain food within Rs. 400 in half an hour, no dairy")
    assert c2.max_budget == 400
    assert c2.budget_strict is False
    assert c2.max_eta == 30
    assert c2.min_spice == 5
    assert c2.jain_only is True
    assert c2.veg_only is True
    assert c2.extra_allergens == ["dairy"]

    c3 = extract_constraints("Something mild and non-veg below 500")
    assert c3.max_spice == 1
    assert c3.veg_only is False
    assert c3.max_budget == 500
    assert c3.budget_strict is True


def test_eta_breakdown_consistency_and_invalid_handling(fix_env):
    tc, _ = fix_env
    # Missing / non-finite / bool inputs safely return None
    for bad_prep, bad_dist in [(None, 2.0), (12, None), (float("nan"), 2.0), (12, float("inf")), (True, 2.0)]:
        assert safe_eta_breakdown(bad_prep, bad_dist) is None
        with pytest.raises(ValueError):
            compute_eta_breakdown(bad_prep, bad_dist)

    # Zero/negative clamped -> never negative
    bd_zero = compute_eta_breakdown(-10, -5.0)
    assert bd_zero == {"prep_minutes": 0, "travel_minutes": 5, "dispatch_buffer_minutes": 3, "eta_minutes": 8}

    # Check end-to-end authoritative ETA consistency for D2114 (R085, Bengaluru)
    h = _auth(tc, diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)
    sr = tc.get("/api/restaurants?city=Bengaluru&max_budget=300&budget_strict=true&max_eta=30&min_spice=4", headers=h).json()
    assert len(sr) == 1
    assert sr[0]["id"] == "R085"
    eta_search = sr[0]["estimated_eta_minutes"]
    assert eta_search == 22
    assert sr[0]["prep_minutes"] == 12
    assert sr[0]["travel_minutes"] == 7
    assert sr[0]["dispatch_buffer_minutes"] == 3

    menu = tc.get("/api/restaurants/R085/menu?max_budget=300&budget_strict=true&max_eta=30&min_spice=4", headers=h).json()
    assert [d["id"] for d in menu["dishes"]] == ["D2114"]
    d2114 = menu["dishes"][0]
    assert d2114["estimated_eta_minutes"] == eta_search
    assert d2114["trust"]["estimated_eta_minutes"] == eta_search
    assert d2114["trust"]["prep_minutes"] == 12
    assert d2114["trust"]["travel_minutes"] == 7

    cart = tc.post("/api/cart/items", json={"dish_id": "D2114", "quantity": 1}, headers=h).json()
    assert cart["eta_minutes"] == eta_search
    assert cart["prep_minutes"] == 12
    assert cart["travel_minutes"] == 7

    prev = tc.post("/api/orders/preview", json={"max_budget": 300, "budget_strict": True, "max_eta": 30}, headers=h).json()
    assert prev["eta_minutes"] == eta_search
    assert prev["trust"]["overall_status"] == "PASS"
    assert prev["can_confirm"] is True

    order = tc.post("/api/orders", json={"confirmation_id": prev["confirmation_id"]}, headers=h).json()
    assert order["eta_minutes"] == eta_search


def test_budget_strict_vs_inclusive_and_request_vs_profile_budget(fix_env):
    tc, _ = fix_env
    # Profile default_budget is 250 (< ₹292), but user specifies request budget "under ₹300" (strict)
    h = _auth(tc, diet="veg", allergens=["peanut"], city="Bengaluru", budget=250)

    # Dish D2114 = ₹272 + ₹20 delivery = ₹292
    add_ok = tc.post("/api/cart/items", json={"dish_id": "D2114", "quantity": 1, "max_budget": 300, "budget_strict": True}, headers=h)
    assert add_ok.status_code == 200
    cart = add_ok.json()
    assert cart["subtotal"] == 272
    assert cart["delivery_fee"] == 20
    assert cart["total_amount"] == 292

    # With request budget ₹300 (strict), ₹292 < ₹300 PASSES inside the add response
    assert cart["trust"]["budget"] == "PASS"
    assert cart["trust"]["budget_source"] == "request"

    # Without request budget, profile budget ₹250 marks budget=FAIL and blocks preview!
    plain_cart = tc.get("/api/cart", headers=h).json()
    assert plain_cart["trust"]["budget"] == "FAIL"
    assert plain_cart["trust"]["overall_status"] == "FAIL"
    fail_prev = tc.post("/api/orders/preview", json={}, headers=h)
    assert fail_prev.status_code == 422
    assert fail_prev.json()["detail"]["code"] == "BUDGET_EXCEEDED"

    # With request budget "under ₹300" (strict), ₹292 < ₹300 PASSES all 6 checks!
    pass_prev = tc.post("/api/orders/preview", json={"max_budget": 300, "budget_strict": True}, headers=h)
    assert pass_prev.status_code == 200
    pd = pass_prev.json()
    assert pd["can_confirm"] is True
    assert pd["trust"]["budget"] == "PASS"
    assert pd["trust"]["budget_source"] == "request"
    assert pd["trust"]["request_budget"] == 300
    assert pd["trust"]["default_budget"] == 250
    assert pd["trust"]["overall_status"] == "PASS"

    # Strict boundary: "under ₹292" must FAIL because 292 is NOT strictly < 292
    strict_eq_fail = tc.post("/api/orders/preview", json={"max_budget": 292, "budget_strict": True}, headers=h)
    assert strict_eq_fail.status_code == 422
    assert strict_eq_fail.json()["detail"]["code"] == "BUDGET_EXCEEDED"

    # Inclusive boundary: "within ₹292" must PASS because 292 <= 292
    inc_eq_pass = tc.post("/api/orders/preview", json={"max_budget": 292, "budget_strict": False}, headers=h)
    assert inc_eq_pass.status_code == 200
    assert inc_eq_pass.json()["trust"]["budget"] == "PASS"

    # Below boundary: "within ₹291" must FAIL
    inc_below_fail = tc.post("/api/orders/preview", json={"max_budget": 291, "budget_strict": False}, headers=h)
    assert inc_below_fail.status_code == 422


def test_trust_layer_fail_and_unknown_checks_block_preview_and_place_order(fix_env):
    tc, SessionLocal = fix_env

    # 1. UNKNOWN budget (no profile budget and no request budget) blocks preview!
    h_nobudget = _auth(tc, diet="veg", allergens=[], city="Bengaluru")
    tc.post("/api/cart/items", json={"dish_id": "D2114", "quantity": 1}, headers=h_nobudget)
    nb_cart = tc.get("/api/cart", headers=h_nobudget).json()
    assert nb_cart["trust"]["budget"] == "UNKNOWN"
    assert nb_cart["trust"]["overall_status"] == "UNKNOWN"
    nb_prev = tc.post("/api/orders/preview", json={}, headers=h_nobudget)
    assert nb_prev.status_code == 422
    assert nb_prev.json()["detail"]["code"] == "TRUST_CHECK_UNKNOWN"

    # 2. allow_over_default_budget=True with NO max_budget -> budget UNKNOWN -> blocks preview!
    h_low = _auth(tc, diet="veg", allergens=[], city="Bengaluru", budget=100)
    tc.post("/api/cart/items", json={"dish_id": "D2114", "quantity": 1, "ignore_default_budget": True}, headers=h_low)
    over_unk = tc.post("/api/orders/preview", json={"allow_over_default_budget": True}, headers=h_low)
    assert over_unk.status_code == 422
    assert over_unk.json()["detail"]["code"] == "TRUST_CHECK_UNKNOWN"

    # 3. UNKNOWN ETA (Mumbai user ordering from Bengaluru store with no Bengaluru address) blocks preview!
    h_mumbai = _auth(tc, diet="veg", allergens=[], city="Mumbai", budget=1000)
    tc.post("/api/cart/items", json={"dish_id": "D2114", "quantity": 1}, headers=h_mumbai)
    eta_unk = tc.post("/api/orders/preview", json={}, headers=h_mumbai)
    assert eta_unk.status_code == 422
    assert eta_unk.json()["detail"]["code"] == "TRUST_CHECK_UNKNOWN"

    # 4. UNKNOWN allergen metadata (even when user has allergens=[]) blocks preview AND place_order!
    h_ok = _auth(tc, diet="veg", allergens=[], city="Bengaluru", budget=1000)
    tc.post("/api/cart/items", json={"dish_id": "D2114", "quantity": 1}, headers=h_ok)
    valid_conf = tc.post("/api/orders/preview", json={"max_eta": 30}, headers=h_ok).json()["confirmation_id"]

    with SessionLocal() as db:
        d = db.get(Dish, "D2114")
        assert d is not None
        d.allergens = None
        d.allergen_info_verified = False
        db.commit()

    unk_preview = tc.post("/api/orders/preview", json={}, headers=h_ok)
    assert unk_preview.status_code == 422
    assert unk_preview.json()["detail"]["code"] == "ALLERGEN_DATA_MISSING"

    unk_place = tc.post("/api/orders", json={"confirmation_id": valid_conf}, headers=h_ok)
    assert unk_place.status_code == 422
    assert unk_place.json()["detail"]["code"] == "ALLERGEN_DATA_MISSING"

    # Restore allergen metadata, then test FAIL ETA check (prep bumped to 25 -> ETA 35 > max_eta 30) on place_order
    with SessionLocal() as db:
        d = db.get(Dish, "D2114")
        assert d is not None
        d.allergens = []
        d.allergen_info_verified = True
        d.prep_minutes = 25
        db.commit()

    eta_fail_place = tc.post("/api/orders", json={"confirmation_id": valid_conf}, headers=h_ok)
    assert eta_fail_place.status_code == 422
    assert eta_fail_place.json()["detail"]["code"] == "ETA_EXCEEDED"


def test_cart_items_snapshot_and_restaurant_mismatch_blocking(fix_env):
    tc, SessionLocal = fix_env
    h = _auth(tc, diet="veg", allergens=[], city="Bengaluru", budget=1000)
    tc.post("/api/cart/items", json={"dish_id": "D2114", "quantity": 1}, headers=h)
    conf_id = tc.post("/api/orders/preview", json={}, headers=h).json()["confirmation_id"]

    # Out-of-band DB swap of dish_id WITHOUT bumping cart.version -> caught by items_snapshot!
    with SessionLocal() as db:
        ci = db.query(CartItem).first()
        assert ci is not None and ci.dish_id == "D2114"
        ci.dish_id = "D2109"
        db.commit()

    swap_resp = tc.post("/api/orders", json={"confirmation_id": conf_id}, headers=h)
    assert swap_resp.status_code == 409
    assert swap_resp.json()["detail"]["code"] == "CART_MISMATCH"

    # Out-of-band restaurant_id mismatch on Cart -> caught!
    with SessionLocal() as db:
        ci = db.query(CartItem).first()
        assert ci is not None
        ci.dish_id = "D2114"
        c = db.query(Cart).first()
        assert c is not None
        c.restaurant_id = "R001"
        db.commit()

    rest_resp = tc.post("/api/orders", json={"confirmation_id": conf_id}, headers=h)
    assert rest_resp.status_code == 409
    assert rest_resp.json()["detail"]["code"] == "CART_MISMATCH"


def test_expired_and_cart_modified_confirmation_invalidation(fix_env):
    tc, SessionLocal = fix_env
    h = _auth(tc, diet="veg", allergens=["peanut"], city="Bengaluru", budget=1000)
    tc.post("/api/cart/items", json={"dish_id": "D2114", "quantity": 1}, headers=h)
    conf1 = tc.post("/api/orders/preview", json={}, headers=h).json()["confirmation_id"]

    # Modify cart -> old confirmation invalid
    tc.patch("/api/cart/items/D2114", json={"quantity": 2}, headers=h)
    r_stale = tc.post("/api/orders", json={"confirmation_id": conf1}, headers=h)
    assert r_stale.status_code == 409
    assert r_stale.json()["detail"]["code"] == "STALE_CONFIRMATION"

    # Expired confirmation rejected
    conf2 = tc.post("/api/orders/preview", json={}, headers=h).json()["confirmation_id"]
    with SessionLocal() as db:
        row = db.get(OrderConfirmation, uuid.UUID(conf2))
        assert row is not None
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        db.commit()
    r_exp = tc.post("/api/orders", json={"confirmation_id": conf2}, headers=h)
    assert r_exp.status_code == 409
    assert r_exp.json()["detail"]["code"] == "CONFIRMATION_EXPIRED"


@pytest.mark.asyncio
async def test_agent_enforces_spicy_under_300_30min_syncs_cart_and_caches_reads(fix_env):
    _, SessionLocal = fix_env
    with SessionLocal() as db:
        user = create_user_account(
            db,
            email="spicy@example.com",
            password="password123",
            full_name="Spicy Diner",
            diet="veg",
            allergens=["peanut"],
            default_budget=250,  # Intentionally lower than ₹292 to prove request budget ₹300 takes precedence!
            default_city="Bengaluru",
        )

        step = {"n": 0}

        async def mock_llm(_c, _sys, _t):
            step["n"] += 1
            if step["n"] == 1:
                # Duplicate search calls -> second must hit per-turn cache!
                return ModelTurnOutput(
                    text="",
                    function_calls=[
                        ModelFunctionCall(name="search_restaurants", args={"city": "Bengaluru"}),
                        ModelFunctionCall(name="search_restaurants", args={"city": "Bengaluru"}),
                    ],
                )
            if step["n"] == 2:
                # Misbehaving LLM tries calling unfiltered get_menu("R085") and adding mild/slow D2109 (Medu Vada Combo)!
                return ModelTurnOutput(
                    text="",
                    function_calls=[
                        ModelFunctionCall(name="get_menu", args={"restaurant_id": "R085"}),
                        ModelFunctionCall(name="add_to_cart", args={"dish_id": "D2109", "quantity": 1}),
                    ],
                )
            if step["n"] == 3:
                # LLM corrects itself and adds strictly matching D2114 (Mysore Masala Dosa Regular, ₹292, spice 4, ETA 22m)
                return ModelTurnOutput(
                    text="",
                    function_calls=[
                        ModelFunctionCall(name="add_to_cart", args={"dish_id": "D2114", "quantity": 1}),
                        ModelFunctionCall(name="preview_order", args={}),
                    ],
                )
            return ModelTurnOutput(
                text="I added Mysore Masala Dosa (Regular) (D2114) — ₹272 + ₹20 delivery = ₹292, spice 4/5, Est. 22 min. Confirm?",
                function_calls=[],
            )

        resp = await run_agent_turn(
            db,
            user,
            message="Order something spicy under ₹300 that arrives in 30 minutes",
            model_caller=mock_llm,
        )

        # 1. Extracted hard constraints persisted accurately
        assert resp.active_constraints == {
            "max_budget": 300,
            "budget_strict": True,
            "max_eta": 30,
            "min_spice": 4,
        }
        # 2. Read cache prevented redundant search execution & timing telemetry is populated
        assert resp.timing.cache_hits >= 1
        assert resp.timing.tool_call_count == len(resp.tool_traces)
        assert resp.timing.total_latency_ms >= 0

        # 3. Mild/slow D2109 (Medu Vada Combo) was BLOCKED from cart
        assert any(
            t.tool_name == "add_to_cart" and t.status == "blocked" and "CONSTRAINT_VIOLATION" in t.summary
            for t in resp.tool_traces
        )

        # 4. Recommendation Trust cards MATCH the actual cart item (D2114 ONLY — never D2109!)
        assert [ci.dish_id for ci in resp.cart.items] == ["D2114"]
        assert [rd.id for rd in resp.recommended_dishes] == ["D2114"]
        assert resp.recommended_dishes[0].trust is not None
        assert resp.recommended_dishes[0].trust.overall_status == "PASS"
        assert resp.recommended_dishes[0].trust.budget == "PASS"
        assert resp.recommended_dishes[0].trust.total_with_delivery == 292
        assert resp.recommended_dishes[0].estimated_eta_minutes == 22

        # 5. Preview passed all 6 mandatory Trust Layer checks
        assert resp.pending_confirmation is not None
        assert resp.pending_confirmation.can_confirm is True
        assert resp.pending_confirmation.trust is not None
        assert resp.pending_confirmation.trust.overall_status == "PASS"
        assert resp.pending_confirmation.request_budget == 300
        assert resp.pending_confirmation.budget_strict is True
        assert resp.pending_confirmation.eta_minutes == 22

        conf_id = str(resp.pending_confirmation.confirmation_id)

        # 6. Turn 2 confirmation preserves Turn 1 request budget ₹300 even without repeating it
        t2_step = {"n": 0}

        async def confirm_llm(_c, _sys, _t):
            t2_step["n"] += 1
            if t2_step["n"] == 1:
                return ModelTurnOutput(
                    text="",
                    function_calls=[ModelFunctionCall(name="place_order", args={"confirmation_id": conf_id})],
                )
            return ModelTurnOutput(text="Order placed!", function_calls=[])

        resp2 = await run_agent_turn(
            db,
            user,
            message="Yes, confirm and place the order",
            session_id=resp.session_id,
            model_caller=confirm_llm,
        )
        assert resp2.placed_order is not None
        assert resp2.placed_order.total_amount == 292
        assert resp2.placed_order.eta_minutes == 22
        assert [it.dish_id for it in resp2.placed_order.items] == ["D2114"]


def test_address_delete_auto_promotes_default_and_invalidates_preview(fix_env):
    tc, _ = fix_env
    h = _auth(tc, diet="veg", allergens=[], city="Bengaluru", budget=1000)

    # User initially has auto-created Home address; add Work as new default
    created = tc.post(
        "/api/addresses",
        json={
            "label": "Work",
            "full_name": "Kiran Rao",
            "phone": "9876543210",
            "house_number": "12",
            "building": "Tech Park",
            "street": "MG Road",
            "area": "Indiranagar",
            "city": "Bengaluru",
            "state": "Karnataka",
            "pin_code": "560038",
            "delivery_instructions": "Ring bell",
            "is_default": True,
        },
        headers=h,
    )
    assert created.status_code == 201
    work_id = created.json()["id"]

    # Create preview bound to Work address
    tc.post("/api/cart/items", json={"dish_id": "D2114", "quantity": 1}, headers=h)
    conf = tc.post("/api/orders/preview", json={"address_id": work_id}, headers=h).json()["confirmation_id"]

    # Deleting Work (the default) blocks old preview (ADDRESS_CHANGED) AND auto-promotes remaining Home address to default
    del_r = tc.delete(f"/api/addresses/{work_id}", headers=h)
    assert del_r.status_code == 204
    stale_r = tc.post("/api/orders", json={"confirmation_id": conf}, headers=h)
    assert stale_r.status_code == 409
    assert stale_r.json()["detail"]["code"] == "ADDRESS_CHANGED"

    addrs = tc.get("/api/addresses", headers=h).json()
    assert len(addrs) == 1
    assert addrs[0]["is_default"] is True


def test_fk_enforced_on_delete_set_null_blocks_fallback_and_preserves_other_flows(tmp_path: Path):
    """Reproduce exact PostgreSQL ON DELETE SET NULL behavior using SQLite PRAGMA foreign_keys=ON."""
    from app.services import commerce as commerce_svc

    db_file = tmp_path / "test_fk_enforced.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_conn, _conn_record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with TestingSession() as db:
        seed_catalog(db, DEFAULT_DATASET_DIR)

    def override_get_db():
        with TestingSession() as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as tc:
            h1 = _auth(tc, diet="veg", allergens=["peanut"], city="Bengaluru", budget=1000)
            h2 = _auth(tc, diet="veg", allergens=[], city="Bengaluru", budget=1000)

            # User 1 has auto-created Home; create Work and Other
            work = tc.post(
                "/api/addresses",
                json={
                    "label": "Work",
                    "full_name": "Kiran Rao",
                    "phone": "9876543210",
                    "house_number": "401",
                    "building": "Tech Tower",
                    "street": "MG Road",
                    "area": "Indiranagar",
                    "city": "Bengaluru",
                    "state": "Karnataka",
                    "pin_code": "560038",
                    "delivery_instructions": "Leave at reception",
                    "is_default": True,
                },
                headers=h1,
            )
            assert work.status_code == 201
            work_id = work.json()["id"]

            other = tc.post(
                "/api/addresses",
                json={
                    "label": "Other",
                    "street": "Church Street",
                    "city": "Bengaluru",
                    "is_default": False,
                },
                headers=h1,
            )
            assert other.status_code == 201
            other_id = other.json()["id"]

            # Create preview bound to Work
            assert tc.post("/api/cart/items", json={"dish_id": "D2114", "quantity": 1}, headers=h1).status_code == 200
            prev = tc.post(
                "/api/orders/preview",
                json={"max_budget": 300, "budget_strict": True, "max_eta": 30, "address_id": work_id},
                headers=h1,
            )
            assert prev.status_code == 200
            conf_id = uuid.UUID(prev.json()["confirmation_id"])

            # 1. Deleting an unrelated address (Other) must NOT invalidate the Work-bound preview
            assert tc.delete(f"/api/addresses/{other_id}", headers=h1).status_code == 204
            with TestingSession() as db:
                c_row = db.get(OrderConfirmation, conf_id)
                assert c_row is not None
                assert str(c_row.address_id) == work_id
                assert c_row.address_invalidated is False

            # 2. Cross-user IDOR delete must return 404 and leave Work + confirmation intact
            assert tc.delete(f"/api/addresses/{work_id}", headers=h2).status_code == 404
            with TestingSession() as db:
                c_row = db.get(OrderConfirmation, conf_id)
                assert c_row is not None and c_row.address_invalidated is False

            # 3. Deleting Work triggers REAL ON DELETE SET NULL (address_id -> NULL) AND sets address_invalidated=True
            assert tc.delete(f"/api/addresses/{work_id}", headers=h1).status_code == 204
            with TestingSession() as db:
                c_row = db.get(OrderConfirmation, conf_id)
                assert c_row is not None
                assert c_row.address_id is None  # Proves real FK ON DELETE SET NULL fired!
                assert c_row.address_invalidated is True
                u = db.get(User, c_row.user_id)
                assert u is not None
                assert commerce_svc.build_preview_out_from_confirmation(db, u, c_row) is None

            # 4. Attempt to place order with old confirmation -> MUST return 409 ADDRESS_CHANGED, ZERO orders created!
            place_resp = tc.post("/api/orders", json={"confirmation_id": str(conf_id)}, headers=h1)
            assert place_resp.status_code == 409
            assert place_resp.json()["detail"]["code"] == "ADDRESS_CHANGED"
            assert tc.get("/api/orders", headers=h1).json() == []

            # 5. Remaining Home address was promoted back to default cleanly
            rem_addrs = tc.get("/api/addresses", headers=h1).json()
            assert len(rem_addrs) == 1
            assert rem_addrs[0]["label"] == "Home"
            assert rem_addrs[0]["is_default"] is True

            # 6. Historical placed order confirmation is NOT marked address_invalidated when its address is later deleted
            work2 = tc.post(
                "/api/addresses",
                json={"label": "Work", "street": "ORR", "city": "Bengaluru", "is_default": False},
                headers=h1,
            ).json()["id"]
            prev2 = tc.post(
                "/api/orders/preview",
                json={"max_budget": 300, "budget_strict": True, "max_eta": 30, "address_id": work2},
                headers=h1,
            ).json()
            conf2_id = uuid.UUID(prev2["confirmation_id"])
            placed = tc.post("/api/orders", json={"confirmation_id": str(conf2_id)}, headers=h1)
            assert placed.status_code == 201
            assert tc.delete(f"/api/addresses/{work2}", headers=h1).status_code == 204
            with TestingSession() as db:
                c2 = db.get(OrderConfirmation, conf2_id)
                assert c2 is not None and c2.used_at is not None and c2.address_invalidated is False
            orders = tc.get("/api/orders", headers=h1).json()
            assert len(orders) == 1
            assert orders[0]["delivery_address"]["label"] == "Work"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
