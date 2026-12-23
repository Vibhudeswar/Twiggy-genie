# TWIGGY GENIE — Comprehensive Project Audit (Phase 1)

**Audit Date:** 2026-12-21  
**Scope:** Full read-only inspection of `backend/`, `frontend/`, `data/`, database schema, MCP server, Gemini integration, evaluation harness, tests, security posture, and docs.  
**Rule Check:** No existing application files were modified during this audit.

---

## 1. Existing Working Functionality (Verified)

| Area | Status | Evidence |
|---|---|---|
| **Database & Seeder** | Working | Neon PostgreSQL migrated (`09016ee27e0c_initial_schema.py`) and seeded with exact IDs (`120` restaurants `R001`–`R120`, `3,000` dishes `D0001`–`D3000`). Batch `ON CONFLICT DO UPDATE` upsert is idempotent. |
| **Authentication & Eval Contract** | Working | `bcrypt` hashing, signed HS256 JWTs with `sub`/`type`/`iat`/`exp`, `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`, and exact `POST /api/eval/token` with allergen synonym normalization (`peanuts -> peanut`). |
| **Profile & Addresses** | Working | User-scoped `GET/PUT /api/profile` and `GET/POST/DELETE /api/addresses` (404 on foreign IDs). |
| **Commerce API & ETA** | Working | Restaurant discovery (now includes safe dish-name matching in `search_restaurants`), menu filtering (`safe_only`), single-restaurant cart with optimistic `version` counter, Haversine × 1.25 ETA & tiered delivery fee, order preview, atomic `place_order`, cancellation rules, and 5-stage lifecycle simulator. |
| **Deterministic Policy Engine** | Working | Structured diet matrix (`veg`, `jain`, `eggetarian`, `nonveg`), fail-closed allergen checks (`NULL` / `allergen_info_verified=False` rejected), closed-restaurant blocking (`409`), budget checks including delivery fee, and `> ₹2,000` high-value guard. |
| **Remote MCP Server (`/mcp`)** | Working | Built with official `mcp 2.4.0` `MCPServer` (Streamable HTTP, `stateless_http=True`, `json_response=True`), Bearer auth (`MCPBearerGateMiddleware` + `TwiggyTokenVerifier`), and all 8 exact typed tools verified via `streamable_http_client`. |
| **Genie AI Agent** | Working | Live `google-genai` integration (`gemini-3.5-flash-lite`) with `truststore` SSL support, `retryDelay`-aware `429` backoff, untrusted vendor bio quarantine, multi-turn DB session state, SSE streaming (`/api/agent/chat/stream`), and Python-enforced Confirmation Gate blocking premature `place_order`. |
| **Evaluation Harness** | Working (25/40 run) | `backend/eval/run_eval.py` supports incremental JSON checkpointing/resume, rate-limit pacing, strict max-tool-round detection, and generates `EVALUATION.md`. |
| **Automated Tests** | Working | `20/20` tests passing across `test_db_seed`, `test_auth`, `test_commerce_and_policy`, `test_mcp`, `test_agent`, and `test_adversarial`. |
| **Next.js Frontend** | Working (build) | `npm run build` passes cleanly; includes AuthModal (Quick Persona/Login/Register), ProfileDrawer, GenieChatPanel (SSE + expandable tool traces), RestaurantBrowser, and CartAndOrdersPanel (live cart + 5-stage order tracker). |
| **Secret Scanning** | Clean | Zero hardcoded secret patterns (API key / DB password prefixes, real Neon creds) found outside gitignored `.env` / `.env.local`. |

---

## 2. Missing Functionality

1. **Remaining Official Evaluations (Phase 2):** Only **25/40** intents in `intents.json` have been evaluated live; intents **#26–#40** remain pending (and #5/#15 should reflect the updated dish-search fix & stricter grader).
2. **Genie Trust Layer Bonus Feature (Phase 5):** No backend-computed per-dish explainability validation object (`PASS` / `FAIL` / `UNKNOWN` for diet, allergens, budget, availability, ETA, recommendation reason) or UI display yet.
3. **Public Cloud Deployment (Phase 6):** Neon PostgreSQL is live, but Render (backend + `/mcp`) and Vercel (frontend) are not yet deployed or tested publicly via MCP Inspector.
4. **Root `.gitignore` & Git Repository:** No `.gitignore` exists at the project root yet (sub-projects have their own `.gitignore`, leaving `backend/eval/*.db` and `backend/twiggy_genie_dev.db` unprotected at root level).
5. **`MCP_TOOLS.md` & `FINAL_REPORT.md` & Demo Script:** `MCP_SETUP.md` exists, while the requested standalone `MCP_TOOLS.md`, 3-minute demo script, and `FINAL_REPORT.md` remain pending.
6. **In-Memory/API Rate Limiting:** No application-level rate limiting on `/api/auth/login`, `/api/auth/register`, `/api/eval/token`, or `/api/agent/chat*`.
7. **Missing Adversarial Tests (Phase 3 Gaps):** Missing explicit automated tests for:
   - Concurrent `add_to_cart` / cart updates (`uq_cart_items_cart_dish` race).
   - Price change or restaurant closing *between* `preview_order` and `place_order`.
   - Invalid/malformed MCP tool arguments.
   - Database connection failure returning clean `503` instead of raw `500`.
   - Gemini API `429` rate-limit backoff & recovery behavior.
   - Cart isolation cross-user test (`GET /api/cart`, `PATCH/DELETE` dish owned in another user's cart).

---

## 3. Critical & High-Priority Bugs Identified

| ID | Severity | Location | Finding | Recommended Fix |
|---|---|---|---|---|
| **BUG-01** | **High** | `backend/app/services/commerce.py` (`place_order`) | `place_order` revalidates `is_open` and diet/allergens, **but does not compare live dish subtotal against `conf.subtotal`**. If a dish price changes in DB after preview, the user gets charged the stale confirmation price. | Recompute live `subtotal = sum(item.dish.price * item.quantity)` inside `place_order` and raise `409 PRICE_CHANGED` if it differs from `conf.subtotal`. |
| **BUG-02** | **High** | `backend/app/services/commerce.py` (`add_to_cart`, `update_cart_item`) | Concurrent `add_to_cart` calls for the same new `(cart_id, dish_id)` can race past the Python check and trigger `IntegrityError` (`uq_cart_items_cart_dish`) resulting in HTTP `500`. Also lacks `with_for_update()` on `Cart` row for PostgreSQL. | Lock `Cart` row (`with_for_update()` on Postgres) and catch `IntegrityError` cleanly as `409 CART_CONFLICT`. |
| **BUG-03** | **High** | `backend/app/api/profile.py` (`PUT /api/profile`) | (a) `if payload.default_budget is not None:` prevents clearing `default_budget` back to `null` ("No limit"). (b) Updating `diet`/`allergens` via REST does not clear `AgentSession.pending_confirmation_id` or report/revalidate incompatible cart items. | Use `model_fields_set` so explicit `null` clears `default_budget`; revalidate cart/clear stale confirmations when `diet` or `allergens` change. |
| **BUG-04** | **Medium** | `backend/app/main.py` (`/health` + exception handlers) | `/health` returns static `ok` without checking DB (`SELECT 1`), and SQLAlchemy `OperationalError` / `SQLAlchemyError` has no clean `503 DATABASE_UNAVAILABLE` JSON handler. | Add DB ping to `/health` (or `/health/ready`) and global `SQLAlchemyError` handler returning sanitized `503`. |
| **BUG-05** | **Medium** | `backend/app/core/config.py` | Default `jwt_secret_key` placeholder is allowed even if `APP_ENV=prod`. | Add startup validation failing fast when `app_env == "prod"` and `jwt_secret_key` is placeholder or `< 32` chars. |
| **BUG-06** | **Medium** | `backend/app/api/agent.py` (line 60) | `chat_stream` sends raw `str(exc)` on unexpected errors inside SSE `error` event, which can expose internal stack/DB/SDK details. | Log full traceback server-side and send a sanitized error message to clients in `prod`. |
| **BUG-07** | **Low** | `frontend/src/components/GenieChatPanel.tsx` (`quickConfirmOrder`) | Inline chat confirmation button passes `preview.requires_high_value_confirm` as `true` immediately on one click without a separate `> ₹2,000` acknowledgment checkbox (unlike `CartAndOrdersPanel.tsx`, which has the checkbox). | Require an explicit confirmation checkbox inside the chat card as well when `total_amount > 2000`. |
| **BUG-08** | **Medium** | `backend/app/mcp/server.py` / `backend/eval/run_eval.py` | `backend/eval/eval_run.db` and `backend/eval/retest_5_15.db` exist as local artifacts; no root `.gitignore` protects them from accidental commit. | Add root `.gitignore` before `git init` / push. |

---

## 4. Security Risk Summary

- **Strong Foundations Already Present:** JWT-derived identity only (no client `user_id`), `bcrypt` password hashing, fail-closed allergen enforcement, atomic single-use confirmation consumption (`UPDATE ... WHERE used_at IS NULL`), parameterized SQLAlchemy ORM queries (SQL injection protected), untrusted vendor text quarantine, and Python Confirmation Gate blocking injection-induced `place_order`.
- **Gaps to Close in Phase 4:**
  1. Startup enforcement of strong `JWT_SECRET_KEY` in `prod`.
  2. Lightweight rate limiting middleware on auth, eval-token, and AI chat endpoints.
  3. Sanitized error responses on SSE stream exceptions and DB errors.
  4. Header safety check on `WWW-Authenticate` in `MCPBearerGateMiddleware` (strip newlines/quotes from error strings).
  5. Verify `NEXT_PUBLIC_*` frontend env vars contain zero private keys/secrets.
  6. Note: user-provided Gemini API key and Neon DB password shared earlier in chat must be rotated before/after public submission.

---

## 5. Competition Score Improvement Opportunities

| Evaluation Area | Points | How to Maximize |
|---|---:|---|
| **Evaluation Framework** | 10 | Complete all **40/40** live official intents with the tightened grader + publish real measured metrics in `EVALUATION.md` and `README.md`. |
| **Security & Guardrails** | 15 | Fix BUG-01–BUG-06, add all 20 adversarial test scenarios in Phase 3, and document every defense in `SECURITY.md`. |
| **MCP Server** | 20 | Deploy backend publicly on Render over HTTPS and verify all 8 tools via **MCP Inspector** against the live public URL (bypassing the local Windows loopback `/mcp` filter). |
| **Agent Quality** | 20 | Already strong (`25×` speedup on unavailable dish queries); ensure inline `> ₹2,000` explicit UX + strict no-fallback grading across all 40 intents. |
| **Bonus: Genie Trust Layer** | +30 pool | Backend-computed `PASS` / `FAIL` / `UNKNOWN` validation breakdown rendered cleanly on every dish & cart recommendation in Next.js (never LLM-invented!). |
