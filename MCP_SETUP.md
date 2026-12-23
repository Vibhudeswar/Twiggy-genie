# Twiggy Genie — Remote MCP Server Guide (`/mcp`)

Twiggy Genie exposes a remote **Streamable HTTP** Model Context Protocol server at `/mcp` built with the official Python MCP SDK (`mcp >= 2.0`).

---

## 1. Authentication

Every request to `/mcp` requires a valid Bearer JWT in the `Authorization` header:

```
Authorization: Bearer <token>
```

You can generate an isolated test token via:
```powershell
$resp = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/eval/token" `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
$resp.token
```

Missing, malformed, or expired tokens are rejected with HTTP `401 Unauthorized`.

---

## 2. Exposed MCP Tools (8 Exact Tools)

| Tool | Key Arguments | Purpose |
|---|---|---|
| `search_restaurants` | `city?`, `cuisine?`, `query?`, `veg_only?`, `max_budget?`, `min_rating?`, `max_eta?`, `open_only?` | Discover open restaurants matching user's diet, allergens, budget, and ETA |
| `get_menu` | `restaurant_id`, `safe_only?`, `veg_only?`, `min_spice?`, `max_spice?`, `max_price?`, `query?` | Retrieve restaurant menu with safety filtering |
| `add_to_cart` | `dish_id`, `quantity?`, `max_budget?`, `ignore_default_budget?` | Validate open status, diet, allergens, and budget before adding to cart |
| `view_cart` | *(none)* | Return cart items, subtotal, delivery fee, total, ETA, and cart version |
| `preview_order` | `max_budget?`, `allow_over_default_budget?` | Revalidate cart and mint single-use `confirmation_id` |
| `place_order` | `confirmation_id`, `high_value_confirmed?` | Atomically claim `confirmation_id` and place order (`high_value_confirmed=true` required above ₹2,000) |
| `track_order` | `order_id` | Return order status and event timeline for the authenticated user |
| `cancel_order` | `order_id`, `reason?` | Cancel order if still in `PLACED` or `ACCEPTED` stage |

---

## 3. Connecting MCP Inspector

1. Start the backend server:
   ```powershell
   cd "c:\Users\ADMIN\OneDrive\Desktop\accijob project\backend"
   uv run uvicorn app.main:app --port 8000
   ```
2. Launch MCP Inspector:
   ```powershell
   npx @modelcontextprotocol/inspector
   ```
3. Configure Transport:
   - **Transport Type:** `Streamable HTTP`
   - **URL:** `http://127.0.0.1:8000/mcp` (or your deployed `https://<domain>/mcp`)
   - **Custom Header:** `Authorization: Bearer <your-token>`
4. Click **Connect** → **List Tools** → test `search_restaurants`, `get_menu("R001")`, `add_to_cart`, `preview_order`, and `place_order`.

---

## 4. External MCP Client JSON Snippet

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "type": "streamable-http",
      "url": "https://your-deployed-backend.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_JWT_TOKEN"
      }
    }
  }
}
```
