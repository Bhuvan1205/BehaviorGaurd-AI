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
  OPENAI_MODEL_NAME=gpt-6-luna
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

3. **Choose the model** (optional). `BEHAVIORGUARD_MODEL` in `.env` selects how raw event data is scored:

   | Value | Scores | Notes |
   |---|---|---|
   | `e10` (default) | one user-day, from logon, USB, file, email and web events | alerts at the end of each day; budget `BEHAVIORGUARD_E10_BUDGET` (default 5 alerts a day per 1,000 users) |
   | `e9` | one user-hour, from logon and USB events | alerts within the hour; budget `BEHAVIORGUARD_E9_BUDGET` (default 50) |
   | `v6` | pre-aggregated windows only | the published pipeline |

   Files with pre-aggregated windows (`logon_count`, `logoff_count`, `unique_pcs`) always use V6, whatever the setting.

   - **Raw event file columns:** `user_id, timestamp, pc, activity`, plus `url` (WWW Visit), `to, cc, bcc, size, attachments`
     (Email Send) and `filename` (File Copy to a USB drive) when you have them. `data/demo_raw_events.csv` is an example.
   - **Live data:** send events to `POST /stream/events` in time order. E10 closes a day when the first event of the next day
     arrives. `POST /stream/flush` closes it by hand; do that after midnight, because later events for a closed day are ignored.
   - **Mail domains:** set `BEHAVIORGUARD_COMPANY_DOMAINS` to your own domains, or all mail counts as external.
   - **Warm-up:** personal baselines start after 5 active days and web novelty after 30 days, so scores are weaker before that.
   - **Model files:** E10 needs `notebooks/models/e10_release/` (in the repository) and the E9 bundle in
     `notebooks/models/e9_release/` (99 MB, git-ignored, so copy it onto the machine first).
   - Run one backend worker, since the learned history is kept in one file (`data/e10_state/` or `data/e9_state/`).

4. **Shutdown**:
   ```bash
   docker compose down
   ```
