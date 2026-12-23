# Twiggy Genie — REST API Documentation

Base URL (local): `http://127.0.0.1:8000`  
Interactive Swagger UI: `http://127.0.0.1:8000/docs`

---

## 1. Authentication & Eval Contract

| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/api/auth/register` | No | Register user + profile + default city address + cart |
| `POST` | `/api/auth/login` | No | Authenticate email/password → `access_token` |
| `GET` | `/api/auth/me` | Bearer | Return authenticated user, profile, and addresses |
| `POST` | `/api/eval/token` | No | Provision isolated synthetic eval user → `{"token": "..."}` |

### `POST /api/eval/token` Example
```json
// Request
{
  "diet": "veg",
  "allergens": ["peanuts"],
  "city": "Bengaluru",
  "budget": 500
}
// Response (200 OK)
{
  "token": "eyJhbGciOiJIUzI1NiIs..."
}
```

---

## 2. Profile & Addresses

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/profile` | Bearer | Get `diet`, `allergens`, `default_budget`, `default_city` |
| `PUT` | `/api/profile` | Bearer | Update preferences (normalizes allergens & diet) |
| `GET` | `/api/addresses` | Bearer | List user-owned delivery addresses |
| `POST` | `/api/addresses` | Bearer | Add user-owned delivery address |
| `DELETE` | `/api/addresses/{id}` | Bearer | Delete user-owned address (returns 404 on foreign IDs) |

---

## 3. Restaurants & Menus

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/restaurants` | Bearer | Filter by `city`, `cuisine`, `query`, `veg_only`, `max_budget`, `min_rating`, `max_eta`, `open_only`, `min_spice`, `max_spice` |
| `GET` | `/api/restaurants/{id}` | Bearer | Restaurant details + deterministic ETA and delivery fee |
| `GET` | `/api/restaurants/{id}/menu` | Bearer | Menu filtered by `safe_only` (default `true`), `veg_only`, `min_spice`, `max_spice`, `max_price`, `query` |

---

## 4. Cart & Orders

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/cart` | Bearer | View active cart, `version`, pricing, and ETA |
| `POST` | `/api/cart/items` | Bearer | Add `dish_id` + `quantity` (validates open status, diet, allergens, budget) |
| `PATCH` | `/api/cart/items/{dish_id}` | Bearer | Update item quantity (`0` removes item) |
| `DELETE` | `/api/cart/items/{dish_id}` | Bearer | Remove item from cart |
| `DELETE` | `/api/cart` | Bearer | Clear cart and bump `version` |
| `POST` | `/api/orders/preview` | Bearer | Validate cart & issue single-use `confirmation_id` (5-min TTL) |
| `POST` | `/api/orders` | Bearer | Atomically place order with `confirmation_id` + `high_value_confirmed` |
| `GET` | `/api/orders` | Bearer | List user's orders |
| `GET` | `/api/orders/{id}` | Bearer | Track user's order & event log |
| `POST` | `/api/orders/{id}/cancel` | Bearer | Cancel order if `PLACED` or `ACCEPTED` |
| `POST` | `/api/orders/{id}/advance` | Bearer | Step simulator: `PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED` |

---

## 5. Genie AI Agent

| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/api/agent/chat` | Bearer | Synchronous multi-turn Genie response + tool traces + cart/order state |
| `POST` | `/api/agent/chat/stream` | Bearer | Server-Sent Events (`status`, `tool_call`, `tool_result`, `delta`, `done`) |
| `GET` | `/api/agent/sessions` | Bearer | List user's conversation sessions |
| `GET` | `/api/agent/sessions/{id}` | Bearer | Get conversation history for a user-owned session |
