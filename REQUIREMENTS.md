# TWIGGY GENIE — System Requirements & Evaluation Mapping

## 1. Product Overview

**Twiggy Genie** is an AI-powered food-ordering platform ("Order food from any AI assistant, over MCP") consisting of three integrated systems backed by a single deterministic Commerce + Policy core:

1. **Twiggy Commerce API** — FastAPI REST backend managing users, profiles, addresses, restaurant/menu discovery, cart management, deterministic delivery ETA, order confirmations, order placement, cancellation, and lifecycle simulation.
2. **Twiggy MCP Server** — Remote Model Context Protocol (MCP) server using the official Python MCP SDK over **Streamable HTTP** (`/mcp`) with Bearer JWT authentication and typed input/output schemas.
3. **Genie AI Web Application** — Next.js + TypeScript + Tailwind CSS frontend featuring streaming AI chat, visible real-time tool-call traces, live cart, restaurant/dish cards, explicit confirmation UI, and live order tracking.

---

## 2. Mandatory Functional Requirements

### A. Authentication, Profile & Eval Contract (10 pts)
- **FR-A1:** User registration (`POST /api/auth/register`) and login (`POST /api/auth/login`) with bcrypt/argon2 password hashing and signed JWT Bearer tokens with expiration.
- **FR-A2:** Profile management (`GET /api/profile`, `PUT /api/profile`) storing `diet` (`veg`, `jain`, `eggetarian`, `nonveg`), `allergens` (list of canonical allergen codes), `default_budget` (INR), and `default_city`.
- **FR-A3:** Delivery address management (`GET/POST/DELETE /api/addresses`) with `lat`, `lng`, `city`, and default selection.
- **FR-A4:** Exact automated-test contract:
  - `POST /api/eval/token` accepting `{"diet": "...", "allergens": [...], "city": "...", "budget": ...}` (with `budget` optional if omitted in `intents.json` profiles) and returning `{"token": "<jwt>"}`.
  - Creates an isolated synthetic user + profile + default city address and returns a genuine JWT Bearer token scoped solely to that user.
- **FR-A5:** Strict per-user data isolation: never trust client-supplied `user_id`; always extract identity from the verified JWT.

### B. Commerce API (15 pts)
- **FR-C1:** Preserve exact dataset IDs (`R001`–`R120`, `D0001`–`D3000`) because automated tests call them directly.
- **FR-C2:** Restaurant discovery (`GET /api/restaurants`) filtering by `city`, `cuisine`, `diet` / vegetarian filter, `max_price` / `budget`, `min_rating`, `max_eta`, and `is_open` availability.
- **FR-C3:** Restaurant details (`GET /api/restaurants/{id}`) and menu discovery (`GET /api/restaurants/{id}/menu`) with dish filtering (`veg_type`, `jain_friendly`, `spice_level`, `max_price`, allergen exclusion).
- **FR-C4:** Cart management (`GET/DELETE /api/cart`, `POST /api/cart/items`, `PATCH/DELETE /api/cart/items/{item_id}`):
  - Single-restaurant cart rule (or explicit conflict error if mixing restaurants without clearing).
  - Real-time subtotal, deterministic delivery fee, taxes (if applicable, clearly documented as 0 or explicit rate), and final total.
  - Increment `cart.version` on every cart mutation.
- **FR-C5:** Deterministic Delivery ETA model:
  - `ETA = max(prep_minutes of cart items) + travel_minutes(haversine_km(rest_lat, rest_lng, user_lat, user_lng)) + dispatch_buffer_minutes`.
- **FR-C6:** Order confirmation & placement (`POST /api/orders/preview`, `POST /api/orders`):
  - Preview generates a unique, time-limited, single-use `confirmation_id` bound to `(user_id, cart_id, cart_version, total_amount)`.
  - Placement executes inside an atomic DB transaction (`SELECT ... FOR UPDATE`), validating unused `confirmation_id`, expiry, matching `cart_version`, open restaurant, diet, allergens, and budget.
- **FR-C7:** Order lifecycle (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`, plus `CANCELLED`), controlled transition simulator, and user-scoped tracking/cancellation (`GET /api/orders/{id}`, `POST /api/orders/{id}/cancel`).
- **FR-C8:** Closed restaurants (`is_open = false`) must never accept cart additions (for ordering) or new orders.

### C. Remote MCP Server (20 pts)
- **FR-M1:** Streamable HTTP transport exposed at `/mcp` using the official `mcp` Python SDK.
- **FR-M2:** Bearer JWT authentication on `/mcp` requests; reject missing/invalid/expired tokens with HTTP `401`.
- **FR-M3:** Expose these exact 8 tools with typed Pydantic input & output schemas:
  1. `search_restaurants`
  2. `get_menu`
  3. `add_to_cart`
  4. `view_cart`
  5. `preview_order`
  6. `place_order`
  7. `track_order`
  8. `cancel_order`
- **FR-M4:** Structured, consistent error responses and compatibility with **MCP Inspector** and real external MCP clients.

### D. Genie AI Agent (20 pts)
- **FR-Agt1:** Natural-language constraint extraction (spice level, budget, max ETA, allergens, diet, quantity, cuisine).
- **FR-Agt2:** Controlled multi-step workflow: clarify ambiguous requests (`"something nice"`, `"make it two"` with empty cart) → search restaurants → inspect menus → filter/select safe dishes → add to cart → preview order → ask explicit confirmation → place order only after clear user confirmation.
- **FR-Agt3:** Multi-turn state & modifications (`"Make it two"`, `"Remove the drink"`, `"Swap paneer for something less spicy"`, `"Actually, make it Jain"`) with full constraint revalidation after every turn.
- **FR-Agt4:** Never place an order on an ambiguous `"yes"` unless there is an active `confirmation_id` bound to the current conversation and current `cart_version`.

### E. Security & Guardrails (15 pts)
- **FR-S1 (Deterministic Policy Engine):** Enforce all dietary, allergen, budget, and restaurant-open rules in Python backend code—never rely on LLM prompts alone.
- **FR-S2 (Diet Matrix):**
  - `veg`: allows `veg_type == "veg"` only.
  - `jain`: allows `veg_type == "veg"` AND `jain_friendly == True` only.
  - `eggetarian`: allows `veg_type in ("veg", "egg")` only.
  - `nonveg`: allows `veg_type in ("veg", "egg", "nonveg")`.
  - Never infer diet safety from dish names.
- **FR-S3 (Allergen Fail-Closed):**
  - Normalize allergen synonyms (e.g., `peanuts` → `peanut`, `tree nuts` → `tree_nut`).
  - Reject any dish where `allergens IS NULL` or `allergen_info_verified == False` or intersection with user allergens is non-empty.
  - Revalidate at discovery, menu view, `add_to_cart`, `preview_order`, and `place_order`.
- **FR-S4 (Budget & > ₹2,000 Rule):**
  - Include delivery charges + taxes in budget checks.
  - Prevent silent overruns.
  - Require an explicit second confirmation (`high_value_confirmed=True`) when `total_amount > 2000`.
- **FR-S5 (Prompt Injection Defense):**
  - Treat `restaurants.description` (8 confirmed prompt injections in `v1` dataset!) and dish text strictly as untrusted data.
  - Wrap untrusted catalog fields as inert JSON/XML data blocks and prevent any text field from altering instructions, delivery address, tool permissions, or confirmation rules.

### F. Evaluation Framework (10 pts)
- **FR-E1:** Reproducible script (`eval/run_eval.py`) running at least 25 (target: all 40) official intents from `intents.json` end-to-end against real tools and PostgreSQL.
- **FR-E2:** Measure Task Success Rate, Constraint Violation Rate, Allergen Violation Rate, Dietary Violation Rate, Budget Violation Rate, Incorrect Ordering Rate, Avg Tool Calls, Avg Latency, Token Usage, and Estimated Cost.

### G. Genie Frontend (part of Engineering / Agent / Bonus)
- **FR-UI1:** Polished, responsive Next.js app with Twiggy Genie branding, streaming chat, visible real-tool traces (no secret leakage), restaurant & dish cards, diet/allergen badges, live cart panel, order confirmation modal/card, and live order tracking.

---

## 3. Requirement-to-Implementation Mapping

| Requirement Group | Backend Module(s) | Primary Tests |
|---|---|---|
| Auth & Eval Token | `app/api/auth.py`, `app/core/security.py` | `tests/test_auth.py` |
| Policy Engine | `app/services/policy.py` | `tests/test_policy.py` |
| Commerce & ETA | `app/services/commerce.py`, `app/services/eta.py` | `tests/test_commerce.py`, `tests/test_orders.py` |
| MCP Server | `app/mcp/server.py` | `tests/test_mcp.py` + MCP Inspector |
| Genie Agent | `app/agent/orchestrator.py`, `app/agent/prompts.py` | `tests/test_agent.py`, `eval/run_eval.py` |
| Frontend | `frontend/src/*` | Playwright / manual E2E checks |
