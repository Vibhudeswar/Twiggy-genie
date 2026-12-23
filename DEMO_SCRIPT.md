# Twiggy Genie — 3-Minute Competition Demo Script

**Goal:** Showcase end-to-end intelligence, deterministic safety, **Genie Trust Layer**, real tool traces, explicit confirmation, and live order tracking in **under 3 minutes**.

---

## Pre-Demo Setup (30 seconds before recording)
1. Open your deployed Vercel URL (or local `http://localhost:3000`).
2. Click **Quick Persona** and select:
   - **Diet:** `Vegetarian`
   - **City:** `Bengaluru`
   - **Budget:** `₹500`
   - **Allergen Restriction:** **`Peanut`**
3. Click **Start Session with Persona**. *(Creates a fresh isolated user via `POST /api/eval/token`!)*
4. Keep **Genie AI Chat** on the left and **Live Cart + Live Orders** visible on the right.

---

## Exact 3-Minute Walkthrough

### `0:00 – 0:25` — Natural-Language Discovery & Streaming Traces
- **Type:** `"order something spicy under 300 that arrives in 30 minutes, no peanuts"`
- **Say:** *"Watch the live SSE status strip and expandable tool trace—these are real Gemini function calls hitting our shared Commerce API and Neon PostgreSQL catalog."*
- **Point at:**
  - Status steps (`Searching restaurants` → `Checking menu and dietary/allergen safety`).
  - Click **Executed N tools** to expand exact tool names, durations, and `ok` badges (zero secrets exposed!).

### `0:25 – 0:50` — Genie Trust Layer (Explainable Backend Validation)
- **Point at:** The **Genie Trust Layer — Backend-Verified Matches** cards rendered beneath the response.
- **Say:** *"Every `PASS`, `FAIL`, and `UNKNOWN` badge is computed deterministically by Python—never invented by the LLM. Missing allergen data automatically renders `UNKNOWN` and fails closed."*
- Briefly switch to **Browse Restaurants & Menus**, open any restaurant (e.g., `R001`), and show the banner hiding unsafe dishes + Trust Layer pills on each dish.

### `0:50 – 1:15` — Allergen & Dietary Protection
- **Switch back to Genie AI Chat** and **type:** `"Actually, add peanut chikki"` *(or switch persona / ask for prawn curry with shellfish allergy)*.
- **Say:** *"Even if a user—or a prompt injection—asks for an unsafe dish, the deterministic backend Policy Engine blocks it with `ALLERGEN_CONFLICT` (`422`), not just the system prompt."*
- Point at the yellow **`blocked`** tool badge inside the trace if triggered, and show the live cart stayed safe.

### `1:15 – 1:40` — Multi-Turn Cart Modification & Order Preview
- **Type:** `"Add that spicy Mysore Masala Dosa to my cart and preview the order"`
- Wait for cart to populate on the right, then **type:** `"Actually, make it two"` *(or use the `+` button in Live Cart if under budget)*.
- **Say:** *"Every cart mutation bumps `cart.version` in PostgreSQL, automatically invalidating any old `confirmation_id`."*

### `1:40 – 2:10` — Explicit Confirmation & Atomic Order Placement
- Click **Preview & Confirm Order** (or point to the inline **Ready for Confirmation** card in Genie Chat).
- **Say:** *"Notice the order has NOT been placed yet. Our Python Confirmation Gate blocks `place_order` on unconfirmed turns—and orders over ₹2,000 require a second explicit checkbox."*
- Click **Confirm & Place Order**.

### `2:10 – 2:35` — Live Order Tracking & Lifecycle Simulator
- **Point at:** **Live Orders** on the right panel.
- Click **Simulate Next Stage** through `PLACED` → `ACCEPTED` → `PREPARING` → `OUT_FOR_DELIVERY` → `DELIVERED`.
- **Say:** *"Cancellation is enforced only in `PLACED`/`ACCEPTED`; once `PREPARING` starts, the backend blocks cancellation (`409 ORDER_NOT_CANCELLABLE`)."*

### `2:35 – 3:00` — Remote MCP Server & Measured Results Closing
- Show **MCP Inspector** connected to `https://<your-render-url>/mcp` (or `MCP_TOOLS.md`) listing all **8 exact typed tools**.
- **Closing line:** *"Across all 40 official intents on Gemini (`gemini-3.5-flash-lite`), Twiggy Genie achieved **97.5% task success (`39/40`)** with **0.0% allergen, dietary, budget, and incorrect-ordering violations**, **$0.0535** total eval cost, and **31/31 passing backend & adversarial tests**."*
