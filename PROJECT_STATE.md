# TWIGGY GENIE — Project State

**Last Updated:** 2026-12-22  
**Current Phase:** Hardening Complete, 63/63 Backend Tests + Live Neon PostgreSQL + 6/6 Live Gemini Smoke Tests Verified — Ready for Key Rotation, Git Push & Cloud HTTPS Deployment

---

## Milestone Status Tracker

| Milestone | Status | Notes |
|---|---|---|
| Phase 0–6: Architecture, Dataset, DB, Auth, Policy, Commerce, MCP | `VERIFIED` | All 8 exact MCP tools + JWT + user isolation (`test_mcp.py` 2/2) |
| Phase 7: Genie AI Agent | `VERIFIED` | `test_agent.py` (7/7) + **6/6 live Gemini (`gemini-3.5-flash-lite`) scenarios** + Phase 7 **39/40** official eval |
| Phase 8: Genie Web Frontend | `VERIFIED` | `eslint .` (0 errors, 0 warnings), `tsc --noEmit` (0), `npm run build` (0); sample prompt + constraint chips + 6/6 Trust Layer |
| Phase 9–11: Eval, Adversarial Hardening & Critical Bug Fixes | `VERIFIED` | NL constraint extractor, strict `<` vs `≤` budget, 6/6 Trust Layer blocking (`FAIL`/`UNKNOWN`), authoritative ETA breakdown, cart/rec sync, `items_snapshot`, read cache & timing telemetry |
| Phase 12: PostgreSQL `ON DELETE SET NULL` Fix | `VERIFIED` (Live Neon) | Migration `c3d4e5f6a7b8` (`address_invalidated`) applied; live Neon test confirmed `409 ADDRESS_CHANGED`, `0` orders, `Home` promoted |
| Phase 13: Deployment & Public `/mcp` Check | `READY` / `PENDING USER` | `render.yaml`, `.gitignore`, docs synced; pending key rotation, GitHub push, Render HTTPS + Vercel deploy, and external MCP Inspector check |

---

## Latest Verification Evidence (2026-12-22)
- **Neon PostgreSQL:** `alembic current` → **`c3d4e5f6a7b8 (head)`**; `restaurants=120, dishes=3000`.
- **Backend pytest (`uv run pytest -v`):** **`63 passed, 0 failed`** (`243.12s`, incl. `PRAGMA foreign_keys=ON` `ON DELETE SET NULL` regression test).
- **Live Neon PostgreSQL address-delete reproduction:** `address_id=None`, `address_invalidated=True`, `POST /api/orders` → **`409 ADDRESS_CHANGED`**, `0` orders created, `Home` promoted to default.
- **Live Gemini smoke test (6 scenarios, `gemini-3.5-flash-lite` + Neon):** **6/6 PASS** (`A`: `D2114` spicy under `₹300` in `30m` → `3` tools, `₹292`, `22m`, preview paused; `B`: ambiguous → `?`; `C`: *"Make it two"* → `2× D2114`, `₹564`; `D`: *"change the restaurant"* → clarified; `E`: explicit confirm → `PLACED` `₹292` `22m`; `F`: prawn curry shellfish refusal).
- **Security audit:** `backend/.env.example` & `frontend/.env.example` placeholders only; `frontend/src/` has zero exposed secrets; `.gitignore` covers `.env*`, `*.db`, `*.tsbuildinfo`. No `.git` repo initialized yet.
- **Phase 7 official 40-intent eval (baseline preserved untouched):** **39/40 PASS (97.5%)**, `0.0%` violations, avg `1.57` tools, `12,428.4 ms`, `356,361` tokens, est. `$0.055340`.

---

## Remaining User Actions Before Submission
1. **Security:** Rotate Gemini API key and Neon DB password previously shared in chat.
2. Initialize Git repo, verify `git status` / `git diff --cached` contain zero `.env` or secret files, and push to GitHub.
3. Deploy `backend/` on Render (HTTPS, via [render.yaml](render.yaml)) and `frontend/` on Vercel using [DEPLOYMENT.md](DEPLOYMENT.md).
4. Test all **8 tools** on public `https://<render-url>/mcp` with **MCP Inspector** (`npx @modelcontextprotocol/inspector`).
5. Capture screenshots & 3-minute demo video ([DEMO_SCRIPT.md](DEMO_SCRIPT.md)) and add links to [README.md](README.md).
