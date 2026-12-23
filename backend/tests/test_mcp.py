"""End-to-end Streamable HTTP MCP protocol integration tests over ASGI + real MCP client."""

import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core import database as db_module
from app.core.config import DEFAULT_DATASET_DIR
from app.core.database import Base, get_db
from app.main import create_app
from app.scripts.seed_db import seed_catalog


@pytest.fixture()
def mcp_test_app(tmp_path: Path):
    db_file = tmp_path / "test_mcp.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    with TestingSession() as db:
        seed_catalog(db, DEFAULT_DATASET_DIR)

    orig_session_local = db_module.SessionLocal
    db_module.SessionLocal = TestingSession

    def override_get_db():
        with TestingSession() as db:
            yield db

    test_app = create_app()
    test_app.dependency_overrides[get_db] = override_get_db

    yield test_app

    test_app.dependency_overrides.clear()
    db_module.SessionLocal = orig_session_local


def test_mcp_rejects_unauthenticated_and_invalid_tokens(mcp_test_app):
    with TestClient(mcp_test_app) as tc:
        no_auth = tc.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert no_auth.status_code == 401

        bad_auth = tc.post(
            "/mcp",
            headers={"Authorization": "Bearer invalid.jwt.token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert bad_auth.status_code == 401


@pytest.mark.asyncio
async def test_mcp_full_commerce_workflow_and_isolation(mcp_test_app):
    async with mcp_test_app.router.lifespan_context(mcp_test_app):
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=mcp_test_app),
            base_url="http://testserver",
        ) as anon_client:
            r1 = await anon_client.post(
                "/api/eval/token",
                json={"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 500},
            )
            assert r1.status_code == 200
            token1 = r1.json()["token"]

            r2 = await anon_client.post(
                "/api/eval/token",
                json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
            )
            assert r2.status_code == 200
            token2 = r2.json()["token"]

        mcp_url = "http://testserver/mcp"
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=mcp_test_app),
            base_url="http://testserver",
            headers={"Authorization": f"Bearer {token1}"},
        ) as http1:
            async with streamable_http_client(mcp_url, http_client=http1) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()

                    tools_resp = await session.list_tools()
                    tool_names = {t.name for t in tools_resp.tools}
                    assert tool_names == {
                        "search_restaurants",
                        "get_menu",
                        "add_to_cart",
                        "view_cart",
                        "preview_order",
                        "place_order",
                        "track_order",
                        "cancel_order",
                    }
                    for t in tools_resp.tools:
                        assert t.input_schema is not None
                        assert t.output_schema is not None

                    # 1. search_restaurants
                    sr = await session.call_tool("search_restaurants", {"city": "Bengaluru", "max_budget": 500})
                    assert not sr.is_error
                    assert sr.structured_content["count"] > 0

                    # 2. get_menu on R001
                    gm = await session.call_tool("get_menu", {"restaurant_id": "R001"})
                    assert not gm.is_error
                    assert gm.structured_content["restaurant"]["id"] == "R001"
                    dish_ids = {d["id"] for d in gm.structured_content["dishes"]}
                    assert "D0001" in dish_ids
                    assert "D0010" not in dish_ids

                    # 3. add_to_cart rejects D0010 (peanut)
                    bad_add = await session.call_tool("add_to_cart", {"dish_id": "D0010", "quantity": 1})
                    assert bad_add.is_error
                    assert "ALLERGEN_CONFLICT" in bad_add.content[0].text

                    # 4. add_to_cart succeeds for D0001
                    good_add = await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
                    assert not good_add.is_error
                    assert good_add.structured_content["subtotal"] == 343

                    # 5. view_cart
                    vc = await session.call_tool("view_cart", {})
                    assert not vc.is_error
                    assert len(vc.structured_content["items"]) == 1

                    # 6. preview_order
                    po = await session.call_tool("preview_order", {})
                    assert not po.is_error
                    conf_id = po.structured_content["confirmation_id"]

                    # 7. place_order with invalid confirmation fails
                    bad_place = await session.call_tool("place_order", {"confirmation_id": "not-a-uuid"})
                    assert bad_place.is_error

                    # 8. place_order with valid confirmation succeeds
                    placed = await session.call_tool("place_order", {"confirmation_id": conf_id})
                    assert not placed.is_error
                    order_id = placed.structured_content["id"]
                    assert placed.structured_content["status"] == "PLACED"

                    # 9. Reusing confirmation_id fails
                    reused = await session.call_tool("place_order", {"confirmation_id": conf_id})
                    assert reused.is_error
                    assert "CONFIRMATION_ALREADY_USED" in reused.content[0].text

                    # 10. track_order succeeds for owner
                    tracked = await session.call_tool("track_order", {"order_id": order_id})
                    assert not tracked.is_error
                    assert tracked.structured_content["id"] == order_id

                    # 11. Cross-user track_order blocked
                    async with httpx2.AsyncClient(
                        transport=httpx2.ASGITransport(app=mcp_test_app),
                        base_url="http://testserver",
                        headers={"Authorization": f"Bearer {token2}"},
                    ) as http2:
                        async with streamable_http_client(mcp_url, http_client=http2) as (r2, w2):
                            async with ClientSession(r2, w2) as sess2:
                                await sess2.initialize()
                                idor_track = await sess2.call_tool("track_order", {"order_id": order_id})
                                assert idor_track.is_error
                                assert "ORDER_NOT_FOUND" in idor_track.content[0].text

                    # 12. Owner cancels order
                    cancelled = await session.call_tool("cancel_order", {"order_id": order_id, "reason": "Changed mind"})
                    assert not cancelled.is_error
                    assert cancelled.structured_content["status"] == "CANCELLED"

                    # 13. Phase 8: blank/whitespace/malformed arguments return structured INVALID_ARGUMENTS
                    bad_gm = await session.call_tool("get_menu", {"restaurant_id": "   "})
                    assert bad_gm.is_error
                    assert "INVALID_ARGUMENTS" in bad_gm.content[0].text

                    bad_add_blank = await session.call_tool("add_to_cart", {"dish_id": "  ", "quantity": 1})
                    assert bad_add_blank.is_error
                    assert "INVALID_ARGUMENTS" in bad_add_blank.content[0].text

                    bad_track = await session.call_tool("track_order", {"order_id": "not-a-uuid"})
                    assert bad_track.is_error
                    assert "INVALID_ARGUMENTS" in bad_track.content[0].text

                    bad_cancel = await session.call_tool("cancel_order", {"order_id": "   "})
                    assert bad_cancel.is_error
                    assert "INVALID_ARGUMENTS" in bad_cancel.content[0].text
