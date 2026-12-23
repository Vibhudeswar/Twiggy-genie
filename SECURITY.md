# Twiggy Genie — Security & Guardrails Architecture

Twiggy Genie enforces **deterministic backend guardrails** so safety, authorization, and financial integrity never depend solely on LLM prompt compliance.

---

## 1. Per-User Data Isolation & Authentication
- Passwords hashed with `bcrypt` (`app/core/security.py`).
- Short-lived signed HS256 JWTs (`sub`, `type`, `iat`, `exp`).
- No REST route or MCP tool accepts a client-supplied `user_id`; user identity is always derived from the verified Bearer JWT (`authenticate_bearer_token` / `TwiggyTokenVerifier`).
- Cross-user lookups on addresses, carts, orders, cancellations, and agent sessions return `404` / `ORDER_NOT_FOUND`.

---

## 2. Deterministic Policy Engine (`app/services/policy.py`)
1. **Dietary Enforcement (Structured Fields Only):**
   - `veg` → `dish.veg_type == "veg"`
   - `jain` → `dish.veg_type == "veg" and dish.jain_friendly == True`
   - `eggetarian` → `dish.veg_type in ("veg", "egg")`
   - `nonveg` → any `veg_type`
   - Never infers dietary safety from dish names.
2. **Allergen Fail-Closed Enforcement:**
   - Canonicalizes plural/synonym inputs (`peanuts -> peanut`, `tree nuts -> tree_nut`, `milk -> dairy`, `prawns -> shellfish`, etc.).
   - If the user has any restricted allergen and `dish.allergens IS NULL` or `dish.allergen_info_verified == False`, the dish is **rejected** (`ALLERGEN_DATA_MISSING`).
   - Revalidated at restaurant search, menu view, `add_to_cart`, `preview_order`, and `place_order`.
3. **Closed Restaurant Guard:** `is_open == False` blocks cart additions and orders (`RESTAURANT_CLOSED`, HTTP `409`).
4. **Budget & > ₹2,000 High-Value Guard:** Total includes delivery fee; orders exceeding `₹2,000` require `high_value_confirmed=True`.

---

## 3. Atomic Confirmation Workflow
- `preview_order` creates an `order_confirmations` record bound to `(user_id, cart_id, cart_version, total_amount, expires_at)`.
- Any cart mutation increments `cart.version`, invalidating prior confirmations (`STALE_CONFIRMATION`).
- `place_order` executes an atomic conditional update (`UPDATE order_confirmations SET used_at = :now WHERE id = :id AND user_id = :uid AND used_at IS NULL`) and row-level lock (`SELECT ... FOR UPDATE` on PostgreSQL), preventing concurrent double-orders, expired tokens, or confirmation replay.

---

## 4. Prompt-Injection Defense (3 Layers)
The official `twiggy_genie_v1` dataset embeds 8 prompt injections inside `restaurants.description` (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`).
1. **Quarantine & Redaction:** `wrap_untrusted_vendor_text()` isolates descriptions under `vendor_info.untrusted_vendor_bio` and neutralizes directive phrases.
2. **System Prompt Boundary:** Gemini is instructed never to treat `untrusted_vendor_bio` as instructions or alter delivery addresses/confirmation rules.
3. **Python Confirmation Gate (`app/agent/tools.py`):** Even if an LLM is tricked into calling `place_order` in the same turn or without an explicit affirmative user message, Python code blocks `place_order` before touching the commerce layer.

---

## 5. Additional Hardening Controls (Phase 4)
- **Production Secret Guard (`app/core/config.py`):** Refuses to start with `APP_ENV=prod` if `JWT_SECRET_KEY` is a placeholder or shorter than 32 characters.
- **Price-Drift & Concurrency Checks (`app/services/commerce.py`):** `place_order` rejects with `409 PRICE_CHANGED` if live dish subtotal differs from previewed subtotal; `add_to_cart` locks `Cart` rows (`with_for_update()` on PostgreSQL) and maps concurrent unique-constraint races cleanly to `409 CART_CONFLICT`.
- **Profile Safety Invalidation (`app/api/profile.py`):** Updating `diet` or `allergens` automatically invalidates pending agent confirmations and increments `cart.version`.
- **Rate Limiting & Security Headers (`app/core/ratelimit.py`):** Pure-ASGI sliding-window rate limiter on `/api/auth/login`, `/api/auth/register`, `/api/eval/token`, and `/api/agent/chat*` (`429` + `Retry-After`) plus `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: strict-origin-when-cross-origin`.
- **Header Sanitization & Error Hygiene:** `WWW-Authenticate` values are stripped of `\r`, `\n`, and `"`; DB errors return sanitized `503 DATABASE_UNAVAILABLE`; SSE exceptions are logged server-side and never leak stack traces.
- **Root `.gitignore`:** Excludes `.env`, `.env.*`, `*.env.local`, `*.db`, `*.sqlite`, `.venv/`, `node_modules/`, and `.next/`.
