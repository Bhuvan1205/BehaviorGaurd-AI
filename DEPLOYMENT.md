# BehaviorGuard-AI Deployment Guide (Local)

This guide explains how to run BehaviorGuard-AI locally with Docker Compose. (The earlier hosted demo and its
cloud deployment steps have been removed.)

---

## 1. Local Deployment (Docker Compose)

The easiest way to run the entire stack (PostgreSQL + FastAPI + React) locally is with Docker Compose.

### Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) installed and running.
- A `.env` file in the root directory (copy `.env.example`; git-ignored; never commit it):
  ```env
  # Required: password for the local PostgreSQL container and the backend
  DB_PASSWORD=choose-a-local-password
  # Used by local scripts (setup_db.py, seed_demo_data.py) that connect from the host
  DB_HOST=localhost
  DB_PORT=5433
  DB_USER=postgres
  DB_NAME=behavior_guard_ai
  # Optional, only for the email stage
  OPENAI_API_KEY=your-api-key-here
  OPENAI_MODEL_NAME=gpt-4o-mini
  ```
  PostgreSQL sets its password only when its data volume is first created. If you change `DB_PASSWORD` later,
  run `docker compose down -v` (this deletes the local database) or change it inside the database with `ALTER USER`.

### Startup Steps

1. **Build and start the containers**:
   ```bash
   docker compose up --build
   ```
   This will:
   - Start the PostgreSQL database and map it to host port `5433` (allowing external scripts to connect to it).
   - Start the FastAPI backend, run database schema setup (`setup_db.py`), and seed the initial demo data (`seed_demo_data.py`).
   - Build and serve the React dashboard using Nginx on port `3000`.

2. **Access the Services**:
   - **Frontend Dashboard**: [http://localhost:3000](http://localhost:3000)
   - **FastAPI Documentation (Swagger)**: [http://localhost:8000/docs](http://localhost:8000/docs)
   - **Database Connection**: `postgresql://postgres:<DB_PASSWORD>@localhost:5433/behavior_guard_ai` (use the password set for `POSTGRES_PASSWORD` / `DB_PASSWORD`; do not commit real passwords)

3. **Optional: switch to the improved E9 model**. Set `BEHAVIORGUARD_MODEL=e9` in `.env` (default is `v6`, the original
   pipeline); `docker-compose.yml` passes it to the backend. E9 mode adds raw logon/USB event uploads and the live
   `/stream/*` endpoints. Run one backend worker in this mode, since stream state is kept in `data/e9_state/state.pkl`.
   The model parts in `notebooks/models/e9_release/` must be present (they are git-ignored because of their size).

4. **Shutdown**:
   ```bash
   docker compose down
   ```
