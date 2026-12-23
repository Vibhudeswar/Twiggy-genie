# TWIGGY GENIE — Implementation Plan & Milestone Roadmap

## Phase & Milestone Sequence

| Milestone | Scope | Key Deliverables | Verification Gate |
|---|---|---|---|
| **M0 — Strategy & Specs** | Requirements, architecture, dataset analysis, risks | `REQUIREMENTS.md`, `ARCHITECTURE.md`, `DATASET_ANALYSIS.md`, `RISK_REGISTER.md`, `IMPLEMENTATION_PLAN.md`, `PROJECT_STATE.md` | User approval of architecture & DB setup |
| **M1 — Dataset Intelligence** | Full inspection of `twiggy_genie_v1.zip` | Verified schemas, injections, 40 intents | Completed (`DATASET_ANALYSIS.md`) |
| **M2 — Database & Seeder** | PostgreSQL schema, Alembic migrations, reproducible dataset seeder | `backend/app/models/*`, `alembic/`, `seed_db.py` | 120 restaurants & 3,000 dishes verified in Postgres with exact IDs |
| **M3 — Auth & Profiles** | Registration, login, JWT, profile, addresses, `POST /api/eval/token` | `backend/app/api/auth.py`, `profile.py`, `eval.py` | Automated tests for register/login, invalid/expired JWT, eval token isolation |
| **M4 — Policy Engine & Commerce API** | Diet, allergen fail-closed, budget, >₹2000, closed restaurant, ETA, cart, confirmation, order simulator | `backend/app/services/policy.py`, `eta.py`, `commerce.py`, `orders.py` | Pytest suite covering all invariants + concurrency test on `place_order` |
| **M5 — Remote MCP Server** | Official MCP Python SDK at `/mcp` (Streamable HTTP, Bearer JWT, 8 typed tools) | `backend/app/mcp/server.py` | Automated MCP client tests + manual verification with MCP Inspector |
| **M6 — Genie AI Agent** | Gemini tool-calling agent, multi-turn session state, prompt-injection isolation, SSE stream | `backend/app/agent/*`, `POST /api/agent/chat` | Multi-turn tests + injection resistance tests |
| **M7 — Genie Web Frontend** | Next.js + Tailwind UI: streaming chat, live tool traces, restaurant/dish cards, live cart, confirmation & tracker | `frontend/src/*` | End-to-end UI flow verified on desktop & mobile viewports |
| **M8 — Evaluation Framework** | Automated 40-intent benchmark measuring accuracy, safety violations, latency, tokens, cost | `backend/eval/run_eval.py`, `EVALUATION.md` | Run all 40 intents, diagnose failures, fix root causes, rerun |
| **M9 — Adversarial Hardening** | Full adversarial & security test suite | `backend/tests/test_adversarial.py` | 100% pass across auth, IDOR, injection, concurrency, allergen, closed-store tests |
| **M10 — Deployment & Submission** | Neon Postgres + Render/Cloud backend+MCP + Vercel frontend, external MCP client test, docs, demo | `DEPLOYMENT.md`, `API_DOCUMENTATION.md`, `MCP_SETUP.md`, `SECURITY.md`, `README.md` | Live deployed smoke test + external MCP verification |
| **M11 — Bonus (Post-Core)** | Only after M2–M10 are `VERIFIED`: Genie Trust Layer, SSE live order tracker, Hinglish/Voice | Bonus modules | Non-regression verified against M8/M9 suites |
