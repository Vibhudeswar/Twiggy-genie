# Twiggy Genie — Production Deployment Guide

Recommended stack: **Neon** (PostgreSQL) + **Render** (FastAPI + Remote `/mcp`) + **Vercel** (Next.js Frontend).

---

## 1. Provision Neon PostgreSQL
1. Create a free project at [neon.tech](https://neon.tech).
2. Copy the PostgreSQL connection string and replace the scheme prefix with `postgresql+psycopg://`:
   ```
   postgresql+psycopg://USER:PASSWORD@ep-xxxx.region.aws.neon.tech/neondb?sslmode=require
   ```
3. Run Alembic migrations and seed the dataset from your local terminal pointing at Neon:
   ```powershell
   cd "c:\Users\ADMIN\OneDrive\Desktop\accijob project\backend"
   $env:DATABASE_URL="postgresql+psycopg://USER:PASSWORD@HOST/neondb?sslmode=require"
   uv run alembic upgrade head
   uv run python -m app.scripts.seed_db
   ```

---

## 2. Deploy Backend + Remote MCP Server on Render
1. Create a **Web Service** on Render pointing to `backend/` as root directory.
2. **Build Command:** `pip install uv && uv sync --frozen --no-dev` (or `pip install .`)
3. **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
4. **Environment Variables:**
   - `APP_ENV=prod`
   - `DATABASE_URL=<your-neon-postgresql+psycopg-url>`
   - `JWT_SECRET_KEY=<32+ char random secret>`
   - `GEMINI_API_KEY=<your-gemini-api-key>`
   - `GEMINI_MODEL=gemini-3.5-flash-lite`
   - `CORS_ORIGINS=https://<your-vercel-app>.vercel.app`
5. Verify `/health` returns `{"status":"ok","service":"twiggy-genie"}` and test `https://<your-render-url>/mcp` with MCP Inspector.

---

## 3. Deploy Frontend on Vercel
1. Import the repository on [vercel.com](https://vercel.com) with **Root Directory** set to `frontend`.
2. **Environment Variable:**
   - `NEXT_PUBLIC_API_URL=https://<your-render-url>`
3. Deploy and verify login, streaming Genie chat, restaurant discovery, cart, confirmation, and order tracking against the live Render API.
