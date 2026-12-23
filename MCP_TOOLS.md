# Twiggy Genie — MCP Tools Reference (`/mcp`)

**Protocol:** Model Context Protocol (MCP) — Official Python SDK (`mcp >= 2.0`)  
**Transport:** Streamable HTTP (`stateless_http=True`, `json_response=True`)  
**Endpoint:** `/mcp`  
**Authentication:** Required on every request: `Authorization: Bearer <JWT>`

> **Security note:** No tool accepts `user_id` as an argument. Authenticated identity is always extracted from the verified Bearer JWT (`TwiggyTokenVerifier` + `get_access_token()`). Missing/invalid/expired tokens return HTTP `401`.

---

## Tool Index (Exact 8 Mandatory Tools)

| # | Tool Name | Purpose | Writes DB? |
|---:|---|---|---|
| 1 | `search_restaurants` | Discover open restaurants matching city, cuisine, diet, allergens, budget, rating, ETA | No |
| 2 | `get_menu` | Retrieve restaurant dishes with policy filtering + Genie Trust Layer report | No |
| 3 | `add_to_cart` | Validate open store, diet, fail-closed allergens & budget, then add dish to cart | Yes |
| 4 | `view_cart` | Inspect user's active cart, pricing breakdown, ETA, and `version` | No |
| 5 | `preview_order` | Revalidate full cart and mint single-use expiring `confirmation_id` | Yes |
| 6 | `place_order` | Atomically consume `confirmation_id`, revalidate price/store/safety, place order | Yes |
| 7 | `track_order` | View status and timestamped lifecycle events of a user-owned order | No |
| 8 | `cancel_order` | Cancel a user-owned order while in `PLACED` or `ACCEPTED` state | Yes |

---

## Detailed Tool Contracts

### 1. `search_restaurants`
Matches restaurant names, cuisines, **and safe dish names** in one call.
- **Inputs:**
  - `city` (`string?`): Defaults to user profile city (`Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Pune`, `Chennai`).
  - `cuisine` (`string?`): Substring match (e.g., `South Indian`, `North Indian`, `Biryani`, `Healthy`, `Desserts`, `Chinese`, `Seafood`, `Street Food`).
  - `query` (`string?`): Substring match across restaurant name, cuisine, and safe dish names.
  - `veg_only` (`bool`, default `false`)
  - `max_budget` (`int?`, `>= 1`): Total budget in INR **including delivery fee**.
  - `min_rating` (`float?`, `0..5`)
  - `max_eta` (`int?`, `>= 1`): Maximum delivery ETA in minutes.
  - `open_only` (`bool`, default `true`)
  - `min_spice` / `max_spice` (`int?`, `0..5`)
  - `limit` (`int`, `1..50`, default `20`)
- **Output (`SearchRestaurantsOutput`):** `{ restaurants: RestaurantOut[], count: int, safety_note: string }`.

### 2. `get_menu`
- **Inputs:**
  - `restaurant_id` (`string`, required): Exact ID (e.g., `R001`).
  - `safe_only` (`bool`, default `true`): Hides diet/allergen-unsafe dishes by default.
  - `veg_only` (`bool`, default `false`)
  - `min_spice` / `max_spice` (`int?`, `0..5`)
  - `max_price` (`int?`, `>= 1`)
  - `query` (`string?`): Substring match on dish name.
- **Output (`MenuOut`):** `{ restaurant: RestaurantOut, dishes: DishOut[], filtered_unsafe_count: int }`.  
  Every `DishOut` includes a backend-computed `trust` (`DishTrustReportOut`) with `PASS` / `FAIL` / `UNKNOWN` checks for `dietary`, `allergen`, `budget`, and `availability`, plus `estimated_eta_minutes` and `recommendation_reason`.
- **Errors:** `RESTAURANT_NOT_FOUND`.

### 3. `add_to_cart`
- **Inputs:**
  - `dish_id` (`string`, required): Exact ID (e.g., `D0001`). Always use ID rather than name (restaurants can share duplicate dish names at different prices).
  - `quantity` (`int`, `1..50`, default `1`)
  - `max_budget` (`int?`, `>= 1`)
  - `ignore_default_budget` (`bool`, default `false`)
- **Output (`CartOut`):** Updated cart items, `version`, `subtotal`, `delivery_fee`, `total_amount`, `eta_minutes`, `default_budget`, `exceeds_default_budget`.
- **Errors:** `DISH_NOT_FOUND`, `RESTAURANT_CLOSED`, `DIET_VIOLATION`, `ALLERGEN_CONFLICT`, `ALLERGEN_DATA_MISSING`, `DIFFERENT_RESTAURANT_IN_CART`, `BUDGET_EXCEEDED`, `CART_CONFLICT`.

### 4. `view_cart`
- **Inputs:** *(none)*
- **Output (`CartOut`):** Active user's cart breakdown.

### 5. `preview_order`
- **Inputs:**
  - `max_budget` (`int?`, `>= 1`)
  - `allow_over_default_budget` (`bool`, default `false`)
- **Output (`OrderPreviewOut`):** `{ confirmation_id, restaurant_id, restaurant_name, cart_version, items, subtotal, delivery_fee, total_amount, eta_minutes, requires_high_value_confirm, exceeds_default_budget, expires_at }`.
- **Rules:** `confirmation_id` expires in **5 minutes** and is bound to `(user_id, cart_id, cart_version, subtotal)`. `requires_high_value_confirm` is `true` when `total_amount > 2000`.
- **Errors:** `EMPTY_CART`, `RESTAURANT_CLOSED`, `DIET_VIOLATION`, `ALLERGEN_CONFLICT`, `ALLERGEN_DATA_MISSING`, `BUDGET_EXCEEDED`.

### 6. `place_order`
- **Inputs:**
  - `confirmation_id` (`string`, required UUID from `preview_order`)
  - `high_value_confirmed` (`bool`, default `false`): Must be `true` when order total exceeds `₹2,000`.
- **Output (`OrderOut`):** Placed order with `id`, `status: "PLACED"`, `items`, `events`, `delivery_address`, `eta_minutes`, and totals.
- **Atomic Guarantees:** PostgreSQL row-level `SELECT ... FOR UPDATE` + conditional `UPDATE order_confirmations SET used_at = :now WHERE id = :id AND user_id = :uid AND used_at IS NULL`. Revalidates `cart_version`, `is_open`, `diet`, `allergens`, and live `dish.price`.
- **Errors:** `INVALID_CONFIRMATION`, `CONFIRMATION_ALREADY_USED`, `CONFIRMATION_EXPIRED`, `STALE_CONFIRMATION`, `HIGH_VALUE_CONFIRMATION_REQUIRED`, `RESTAURANT_CLOSED`, `PRICE_CHANGED`, `DIET_VIOLATION`, `ALLERGEN_CONFLICT`, `ALLERGEN_DATA_MISSING`.

### 7. `track_order`
- **Inputs:** `order_id` (`string`, required UUID).
- **Output (`OrderOut`):** Current status (`PLACED` → `ACCEPTED` → `PREPARING` → `OUT_FOR_DELIVERY` → `DELIVERED` | `CANCELLED`) and append-only `events` timeline.
- **Errors:** `INVALID_ORDER_ID`, `ORDER_NOT_FOUND` (also returned for another user's order ID to prevent IDOR enumeration).

### 8. `cancel_order`
- **Inputs:**
  - `order_id` (`string`, required UUID)
  - `reason` (`string`, default `"Cancelled by user"`)
- **Output (`OrderOut`):** Updated order with `status: "CANCELLED"` and audit event.
- **Errors:** `INVALID_ORDER_ID`, `ORDER_NOT_FOUND`, `ORDER_NOT_CANCELLABLE` (cannot cancel once `PREPARING`, `OUT_FOR_DELIVERY`, or `DELIVERED`).

---

## Testing With MCP Inspector
1. Obtain a real JWT using `POST /api/eval/token`.
2. Start MCP Inspector: `npx @modelcontextprotocol/inspector`.
3. Select **Streamable HTTP**, set URL to `https://<your-render-url>/mcp` (or local `http://127.0.0.1:8000/mcp` outside loopback-intercepting proxies), add header `Authorization: Bearer <JWT>`.
4. Connect → **List Tools** → confirm all 8 tools with typed schemas appear → run `search_restaurants` → `get_menu("R001")` → `add_to_cart("D0001")` → `preview_order` → `place_order` → `track_order` → `cancel_order`.
