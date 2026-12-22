# BehaviorGuard-AI — Backend Technical Report

> **Prepared for:** Project Report & Research Paper  
> **System:** BehaviorGuard-AI — Insider Threat Detection Platform  
> **Stack:** Python 3.10 · FastAPI · PostgreSQL 15 (Docker) · scikit-learn · hdbscan · LangChain · OpenAI GPT-6 Luna  
> **Date:** June 2026, updated December 2026

> **December 2026 update.** This report now describes the current system:
> - **Causal features (Dec 19).** The app's 10 features use each user's previous 20 windows only, matching a retrained "causal" Isolation Forest. Before this, the app computed 8 of 10 features differently from the research notebooks.
> - **Optional E9 model.** A second model can be switched on with `BEHAVIORGUARD_MODEL=e9` (default `v6`). It adds USB events, 8 new features, a learned combiner, one alert per user-day and live (streaming) scoring.
> - **Local deployment only.** The hosted demo (Supabase, Render and Vercel) was removed, and database credentials are no longer hard-coded.
> - **Evaluation on ground truth.** Section 16 summarizes results on the CERT insider ground truth. Some earlier claims did not hold up and are corrected there.

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [System Overview & Architecture](#2-system-overview--architecture)
3. [Technology Stack & Justifications](#3-technology-stack--justifications)
4. [Database Architecture](#4-database-architecture)
   - 4.1 Schema Design & Schema Namespaces
   - 4.2 Migration History (M1–M8)
   - 4.3 Key Tables & Columns
   - 4.4 Indexing Strategy
   - 4.5 Role-Based Access Control (RBAC)
5. [Application Layer — FastAPI Backend](#5-application-layer--fastapi-backend)
   - 5.1 Application Entry Point & Lifespan
   - 5.2 CORS Policy
   - 5.3 Database Connection Layer
   - 5.4 Authentication System
   - 5.5 REST API Endpoint Catalogue
6. [ML Pipeline — Phase 1: Batch Behavioral Analysis](#6-ml-pipeline--phase-1-batch-behavioral-analysis)
   - 6.1 Pipeline Overview (6 Steps)
   - 6.2 Step 1 — Data Ingestion & Validation
   - 6.3 Step 2 — Feature Engineering
   - 6.4 Step 3 — ML Inference (V6 Pipeline)
   - 6.5 Step 4 — Risk Score Persistence
   - 6.6 Step 5 — Alert Threshold Engine
   - 6.7 Step 6 — Email RAG Analysis (Asynchronous)
   - 6.8 E9 Model Mode (Raw Events, USB, Live Scoring)
7. [ML Pipeline — Phase 2: Email Analysis via RAG](#7-ml-pipeline--phase-2-email-analysis-via-rag)
   - 7.1 Email Ingestion & Preprocessing
   - 7.2 Email Risk Scoring & Filtering
   - 7.3 Policy Document Parsing
   - 7.4 Prompt Structure
   - 7.5 LLM Call with Structured Output
   - 7.6 Verdict Categories & Output Format
8. [Model Architecture & ML Design Decisions](#8-model-architecture--ml-design-decisions)
   - 8.1 Feature Set (10 Behavioral Features)
   - 8.2 HDBSCAN Clustering
   - 8.3 Isolation Forest (Global)
   - 8.4 V6 Hybrid Risk Score Formula
   - 8.5 Model Artifact Management (Singleton Pattern)
   - 8.6 Model Version History (V0–V6, causal V6, E9)
9. [Asynchronous Job Management](#9-asynchronous-job-management)
10. [Alert Generation Logic](#10-alert-generation-logic)
11. [Deployment Architecture](#11-deployment-architecture)
    - 11.1 Docker & Docker Compose
    - 11.2 Entrypoint Bootstrap
    - 11.3 Configuration & Model Switch
12. [Security Design](#12-security-design)
13. [Data Flow Diagram](#13-data-flow-diagram)
14. [API Reference Summary](#14-api-reference-summary)
15. [Design Trade-offs & Research Justifications](#15-design-trade-offs--research-justifications)
16. [Evaluation on CERT Ground Truth](#16-evaluation-on-cert-ground-truth)
17. [Limitations & Future Work](#17-limitations--future-work)

---

## 1. Executive Summary

**BehaviorGuard-AI** is an AI-powered insider threat detection platform designed for enterprise security operations centers (SOCs). The system monitors employee behavioral patterns extracted from daily operational logs (logon/logoff events, device usage, timing patterns) and email communications to identify anomalous behavior that may indicate insider threats, data exfiltration, or policy violations.

The backend consists of three integrated subsystems:

| Subsystem | Function |
|-----------|----------|
| **REST API** (FastAPI) | Exposes all data to the frontend dashboard via authenticated endpoints |
| **Behavioral ML Pipeline** | Transforms log CSVs into risk-scored hourly behavioral windows. Default V6: HDBSCAN clustering + Isolation Forest. Optional E9: Isolation Forest + peer-group models + HDBSCAN fitted offline, combined by a learned model, with logon **and USB** events and live scoring |
| **Email RAG Pipeline** | Analyzes emails of high-risk users against corporate security policy using LLM (GPT-6 Luna) |

The system achieves a **two-layer detection** approach:
- **Layer 1 (Behavioral ML):** Detects anomalies in login/device behavior. V6 is fully unsupervised. E9 adds a combiner trained on labeled CERT insiders (r4.2)
- **Layer 2 (LLM-based RAG):** Applies domain-specific policy reasoning to email communications for explainable verdicts

---

## 2. System Overview & Architecture

```
┌────────────────────────────────────────────────────────────────────┐
│                        BehaviorGuard-AI                            │
│                                                                    │
│  ┌────────────┐        ┌─────────────────────────────────────┐    │
│  │  Frontend  │◄──────►│         FastAPI Backend              │    │
│  │ (React/TS) │  REST  │   app/main.py  +  app/api/routes.py │    │
│  └────────────┘        └──────────────┬──────────────────────┘    │
│                                       │                            │
│              ┌────────────────────────┼────────────────────┐       │
│              ▼                        ▼                    ▼       │
│  ┌──────────────────┐  ┌────────────────────┐  ┌────────────────┐ │
│  │  Feature Engine  │  │   ML Inference     │  │  Email RAG     │ │
│  │  feature_engine  │  │   inference.py     │  │  Pipeline      │ │
│  │  .py             │  │  (V6 or E9 model)  │  │  email_pipeline│ │
│  └────────┬─────────┘  └────────┬───────────┘  └──────┬─────────┘ │
│           │                     │                      │           │
│           └─────────────────────┼──────────────────────┘           │
│                                 ▼                                  │
│                    ┌────────────────────────┐                      │
│                    │  PostgreSQL 15 (Docker) │                      │
│                    │  ┌──────────────────┐  │                      │
│                    │  │  core schema     │  │                      │
│                    │  │  events schema   │  │                      │
│                    │  │  features schema │  │                      │
│                    │  │  security schema │  │                      │
│                    │  │  ml schema       │  │                      │
│                    │  │  audit schema    │  │                      │
│                    │  └──────────────────┘  │                      │
│                    └────────────────────────┘                      │
│                                                                    │
│                    ┌────────────────────────┐                      │
│                    │  OpenAI GPT-6 Luna API  │                      │
│                    │  (LangChain wrapper)    │                      │
│                    └────────────────────────┘                      │
└────────────────────────────────────────────────────────────────────┘
```

### Architectural Pattern

The backend follows a **layered service architecture**:

- **Presentation Layer:** `app/api/routes.py` — All HTTP endpoints, request validation, response serialisation
- **Service Layer:** `app/services/` — Business logic, ML pipelines, email processing
- **Core/Infrastructure Layer:** `app/core/`, `app/api/db.py` — Model loading, database connectivity
- **Schema Layer:** `app/schemas/` — Pydantic data models (input validation)
- **Data Layer:** PostgreSQL with six domain-specific schemas

---

## 3. Technology Stack & Justifications

### 3.1 Runtime & Framework

| Component | Choice | Justification |
|-----------|--------|---------------|
| Language | Python 3.10 | Dominant in data science; native compatibility with scikit-learn, pandas, langchain |
| API Framework | FastAPI 0.100+ | Async-capable, auto-generates OpenAPI docs, Pydantic integration for type-safe requests |
| ASGI Server | Uvicorn | Lightweight, production-ready ASGI runner for FastAPI |
| Database Driver | psycopg2 (RealDictCursor) | Mature PostgreSQL adapter; RealDictCursor returns column-keyed dicts, simplifying response serialisation |

### 3.2 Machine Learning

| Component | Choice | Justification |
|-----------|--------|---------------|
| Primary Clustering | HDBSCAN (scikit-learn ≥1.3) | Density-based clustering; no need to specify cluster count; noise label (-1) directly maps to anomaly signal; robust to varying cluster density |
| Global Anomaly Detection | Isolation Forest | Unsupervised; efficient O(n log n); no ground-truth labels required; produces continuous contamination score usable as a secondary signal |
| Feature Scaling | RobustScaler (per context, for HDBSCAN); StandardScaler (global IF) | RobustScaler resists outliers within each Shift × Role group; the causal IF was trained with a StandardScaler |
| E9 detectors (optional) | Isolation Forest, KMeans peer groups + per-group IF ("V3"), HDBSCAN via `hdbscan.approximate_predict` | Fitted offline once; applied to new windows without refitting, which makes live scoring possible |
| E9 combiner (optional) | HistGradientBoosting (depth 3, 200 iterations) | Learns how to weigh detector ranks and features from labeled CERT r4.2 insiders; the final score also keeps an unsupervised IF/V3 part |
| Model Serialization | joblib | Binary serialization of trained sklearn estimators; faster than pickle for NumPy arrays |

### 3.3 LLM / RAG Layer

| Component | Choice | Justification |
|-----------|--------|---------------|
| LLM Provider | OpenAI GPT-6 Luna | Cost-effective; structured JSON output mode; strong instruction-following for policy analysis |
| Orchestration | LangChain (langchain-openai) | Provides `ChatOpenAI` abstraction, handles API retries, streaming, token management |
| RAG Approach | Policy-grounded (structured doc parsing, no vector DB) | The policy document is small enough (< 20 sections) to fit in a single context window; eliminates embedding infrastructure overhead |

### 3.4 Database

| Component | Choice | Justification |
|-----------|--------|---------------|
| RDBMS | PostgreSQL 15 | ACID compliance; JSONB support (feature vectors); UUID primary keys; mature partitioning; strong ecosystem |
| Hosting | Local Docker container (`postgres:15-alpine`, host port 5433) | Simple, reproducible setup; the earlier hosted demo database was removed in December 2026 |

---

## 4. Database Architecture

### 4.1 Schema Design & Namespaces

The database `behavior_guard_ai` is divided into **six logical schemas** reflecting domain separation:

| Schema | Purpose |
|--------|---------|
| `core` | Master data — users, departments, roles, devices |
| `events` | Raw activity events — login, file, email, HTTP |
| `features` | Derived ML features — hourly behavioral windows |
| `ml` | ML model registry — models, versions, training runs |
| `security` | Detection outputs — risk scores, alerts, email analysis results, admin auth |
| `audit` | Compliance and experiment tracking |

**Justification:** Schema separation enforces logical boundaries analogous to microservice domains. It enables fine-grained RBAC at the schema level (e.g., `ml_service` only accesses `features` and `ml`; `read_only_analyst` has SELECT across core schemas) and avoids table name collisions.

### 4.2 Migration History (M1–M8)

The database evolved through **8 sequential SQL migration scripts** tracking the system's development milestones:

#### Migration 1 (DB M1.sql) — Foundation Schema
- Creates the six schemas: `core`, `events`, `features`, `ml`, `security`, `audit`
- Establishes `core.departments`, `core.roles`, `core.users`, `core.devices`
- Creates raw event tables: `events.login_events`, `events.file_events`, `events.email_events`, `events.http_events`
- Initial `ml.models`, `ml.model_versions`, `ml.training_runs` tables
- Initial (simple) `security.risk_scores` and `security.alerts` tables
- Creates four PostgreSQL roles with scoped privileges

#### Migration 2 (DB M2.sql) — Daily Feature Engineering Function
- Implements a PL/pgSQL stored function `features.compute_daily_features(p_feature_version INT)`
- Aggregates login counts, failed logins, file accesses, email activity, HTTP requests, after-hours activity across all event tables into `features.user_daily_features`
- Demonstrates the initial SQL-native feature engineering approach (later replaced by Python pipeline)

#### Migration 3 (DB M3.sql) — Rule-Based Risk Scoring Engine
- First risk scoring implementation using weighted SQL arithmetic:
  ```sql
  risk_score = failed_logins*3 + external_emails*4 + file_access*1.5 + http*0.5
  anomaly_flag = risk_score > 60
  ```
- Represents Milestone 3: deterministic threshold-based detection (later superseded by ML models)

#### Migration 4 (DB M4.sql) — Alert Generation
- Inserts HIGH-severity OPEN alerts for anomalous users with de-duplication logic

#### Migration 5 (DB M5.sql) — ML Feature Store & Partitioned Tables
- Creates `features.user_behavior_features` as a **range-partitioned table** on `window_start` (monthly partitions for 2026-01 and 2026-02)
- Creates `security.risk_scores_new` as range-partitioned table on `window_start`
- Adds V5 columns: `anomaly_score`, `event_timestamp`, `risk_level`, `alert_flag`, `feature_vector` (JSONB), `cluster_probability`, `if_anomaly`

#### Migration 6 (DB M6.sql) — Email Analysis Results Table
- Creates `security.email_analysis_results` with:
  - `verdict VARCHAR(50)` — one of 'Normal', 'Flagged', 'Human Review Required'
  - `explanation TEXT` — LLM-generated evidence-based reasoning
  - `policy_sections_used TEXT[]` — PostgreSQL array of policy section names

#### Migration 7 (DB M7.sql) — Table Swap (Partitioned→ Final Schema)
- Adds March/April 2026 partitions to feature and risk score tables
- Performs the table swap: `security.risk_scores_old` → archived, `security.risk_scores_new` → becomes `security.risk_scores`

#### Migration 8 (DB M8.sql) — Flat Table Recreation for Phase 2
This is the **final production schema**. The partitioned tables were replaced with flat (non-partitioned) tables for operational simplicity:

- **`security.risk_scores`** — BIGSERIAL PK; columns for `batch_date` (DATE), `window_start` (TIMESTAMP), `shift`, `role_group`, `cluster_id`, `hdbscan_label`, `is_noise`, `if_score`, `risk_score`, `risk_level`, `anomaly_flag`, `alert_flag`, `feature_vector` (JSONB), `cluster_probability`, `if_anomaly`
- **`features.user_behavior_features`** — BIGSERIAL PK; columns for all 10 raw features and 3 raw aggregations (logon_count, logoff_count, unique_pcs)
- **`security.alerts`** — Batch-oriented: `anomaly_count`, `window_days`, `severity`, `status`, `email_analysis_triggered`

**Justification for moving from partitioned to flat:** The weekly batch cadence produces a manageable data volume. Partitioned tables introduced complexity in migration scripts and query plans; a flat table with composite indexes (user_id, batch_date) provides equivalent query performance at this scale while being far easier to operate.

### 4.3 Key Tables & Columns

#### `security.risk_scores` (Production)
```
score_id           BIGSERIAL PK
user_id            UUID → core.users
batch_date         DATE          — weekly batch identifier
window_start       TIMESTAMP     — hour-of-week slot (e.g., 2026-06-09 14:00:00)
shift              VARCHAR(10)   — 'Day' | 'Evening' | 'Night'
role_group         VARCHAR(50)   — normalized role name from core.roles
hdbscan_label      INTEGER       — HDBSCAN cluster label (-1 = noise)
is_noise           BOOLEAN       — true when hdbscan_label == -1
if_score           DOUBLE        — Isolation Forest decision function value
risk_score         DOUBLE        — composite [0,1] score
risk_level         VARCHAR(20)   — 'LOW' | 'GUARDED' | 'ELEVATED' | 'HIGH'
anomaly_flag       BOOLEAN       — true when risk_score > 0.6
alert_flag         BOOLEAN       — true when persistent anomaly threshold met
feature_vector     JSONB         — {z_logon, z_pcs, logon_deviation, ...} for audit
cluster_probability DOUBLE        — HDBSCAN membership probability
if_anomaly         BOOLEAN       — true when IF predicts -1
```

#### `events.email_events`
```
id                 UUID PK
user_id            UUID → core.users
employee_id        VARCHAR(50)
email_date         TIMESTAMP
event_timestamp    TIMESTAMP
pc                 VARCHAR(50)   — workstation identifier
sender_email       VARCHAR(150)
recipient_to       TEXT
recipient_count    INTEGER
external_recipient BOOLEAN       — true if any recipient is outside @dtaa.com
activity           VARCHAR(50)   — 'SEND' | 'RECEIVE'
subject            VARCHAR(255)
size_bytes         BIGINT
attachment_count   INTEGER
content            TEXT          — email body
```

#### `security.email_analysis_results`
```
analysis_id        UUID PK
user_id            UUID → core.users
batch_date         DATE
verdict            VARCHAR(50)   — 'Normal' | 'Flagged' | 'Human Review Required'
explanation        TEXT          — LLM-generated rationale
policy_sections_used TEXT[]      — referenced policy sections
```

### 4.4 Indexing Strategy

| Index | Table | Columns | Purpose |
|-------|-------|---------|---------|
| `idx_risk_user_date` | `security.risk_scores` | `(user_id, batch_date)` | Per-user history queries |
| `idx_risk_anomaly` | `security.risk_scores` | `(anomaly_flag)` | Filter anomalous records |
| `idx_risk_batch` | `security.risk_scores` | `(batch_date DESC)` | Latest batch lookups |
| `idx_alerts_user` | `security.alerts` | `(user_id)` | Per-user alert history |
| `idx_alerts_status` | `security.alerts` | `(status)` | Open alert filtering |
| `idx_email_user_time` | `events.email_events` | `(user_id, event_timestamp)` | Temporal email joins |
| `idx_behavior_user_time` | `features.user_behavior_features` | `(user_id, batch_date)` | Feature history lookups |
| `idx_email_analysis_user_batch` | `security.email_analysis_results` | `(user_id, batch_date DESC)` | Per-user analysis history |
| `idx_login_user_time` | `events.login_events` | `(user_id, event_timestamp)` | Login event lookups |

### 4.5 Role-Based Access Control (RBAC)

Four PostgreSQL roles are defined with the principle of least privilege:

| Role | Schema Permissions | Purpose |
|------|--------------------|---------|
| `db_admin` | ALL on all schemas | Database administration |
| `backend_service` | SELECT/INSERT/UPDATE/DELETE on core, events, features, security | FastAPI application user |
| `ml_service` | SELECT/INSERT/UPDATE on features, ml | Notebook/training jobs |
| `read_only_analyst` | SELECT on core, events, features, security | Reporting/auditing |

---

## 5. Application Layer — FastAPI Backend

### 5.1 Application Entry Point & Lifespan

**File:** `app/main.py`

FastAPI uses a **lifespan context manager** (replacing deprecated `@app.on_event("startup")`) to perform initialization before the server accepts requests:

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    conn, cur = get_cursor()
    try:
        ensure_admin_tables(cur)   # Creates security.admin_users + sessions if absent
        conn.commit()
    finally:
        cur.close()
        conn.close()
    yield  # Server runs here
```

**Justification:** The lifespan approach is the FastAPI-recommended pattern as of v0.93+. It ensures the admin authentication tables exist before the first request, avoiding race conditions in multi-worker deployments. The `ensure_admin_tables` function also seeds a default `analyst` / `Admin@123` demo admin using `INSERT ... ON CONFLICT DO NOTHING`, making the system immediately usable after first deploy.

### 5.2 CORS Policy

```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

A permissive CORS policy (`allow_origins=["*"]`) is used for development convenience. In the Docker setup the frontend reaches the API through its Nginx reverse proxy, so CORS is not needed there. **In a production hardening step**, this should be restricted to specific domains.

### 5.3 Database Connection Layer

**File:** `app/api/db.py`

```python
def get_connection():
    host = os.getenv("DB_HOST", "localhost")
    sslmode = os.getenv("DB_SSLMODE", "prefer")
    return psycopg2.connect(
        dbname=..., user=..., password=os.getenv("DB_PASSWORD", ""), host=..., port=...,
        connect_timeout=10,
        sslmode=sslmode,
        options="-c statement_timeout=25000",
    )

def get_cursor():
    conn = get_connection()
    return conn, conn.cursor(cursor_factory=RealDictCursor)
```

**Key design decisions:**

1. **Per-request connections:** Each API handler opens and closes its own connection. This is simple and safe at the current scale; a connection pool (or PgBouncer) would be needed for many concurrent users.
2. **Configurable SSL, no built-in credentials:** `sslmode` comes from `DB_SSLMODE` (default `prefer`). The password comes only from `DB_PASSWORD` in the environment or `.env`; nothing is hard-coded.
3. **Statement timeout:** `statement_timeout=25000ms` (25 seconds) prevents runaway analytical queries from blocking the server indefinitely.
4. **`RealDictCursor`:** Returns rows as `dict`-like objects keyed by column name, which directly serializes to JSON without manual column mapping.
5. **Explicit resource cleanup:** Every route handler uses `try/except/finally` with `cur.close()` + `conn.close()` to prevent connection leaks.

### 5.4 Authentication System

The system implements a **stateful session-token authentication** scheme without JWT:

#### Admin Registration
- `POST /auth/register` — Creates new admin with SHA-256 hashed password

#### Admin Login (`POST /auth/login`)
1. Queries `security.admin_users` for username match
2. Compares `SHA-256(password)` against stored `password_hash`
3. On success: generates a `secrets.token_urlsafe(32)` (cryptographically secure 256-bit random token)
4. Inserts into `security.admin_sessions` with `expires_at = CURRENT_TIMESTAMP + INTERVAL '12 hours'`
5. Returns `{token, admin_info}` to client

#### Session Validation (`get_current_admin` helper)
```python
def get_current_admin(cur, authorization: Optional[str]):
    token = authorization.replace("Bearer ", "", 1).strip()
    cur.execute("""
        SELECT s.*, a.*
        FROM security.admin_sessions s
        JOIN security.admin_users a ON a.admin_id = s.admin_id
        WHERE s.session_token = %s
          AND s.is_active = TRUE
          AND s.expires_at > CURRENT_TIMESTAMP
        LIMIT 1
    """, (token,))
    row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Session expired or invalid")
    return row
```

Every protected endpoint calls `get_current_admin(cur, authorization)` as its first step, raising HTTP 401 if the token is invalid or expired.

#### Logout (`POST /auth/logout`)
- Sets `is_active = FALSE` on the session record (soft invalidation, not deletion)

**Design Justification:** Stateful sessions stored in the DB (as opposed to JWTs) allow immediate invalidation (logout is instant and guaranteed). JWTs cannot be revoked before expiry without a blocklist. The DB-backed approach is appropriate for an internal security tool with a small admin user base.

**Security Note:** SHA-256 without salt is used for password hashing. For production, **bcrypt or Argon2** with per-user salts is strongly recommended.

### 5.5 REST API Endpoint Catalogue

| Method | Path | Description |
|--------|------|-------------|
| GET | `/` | Health check |
| POST | `/auth/login` | Admin login |
| POST | `/auth/register` | Admin registration |
| POST | `/auth/logout` | Session invalidation |
| GET | `/auth/me` | Current admin profile |
| GET | `/users` | All active users with risk aggregates |
| GET | `/users/{user_id}` | Single user detail with risk metrics |
| GET | `/dashboard/summary` | Full dashboard payload (single SQL CTE) |
| GET | `/history` | Per-user risk score history + weekly trends |
| GET | `/alerts` | Filtered alerts list |
| PATCH | `/alerts/{alert_id}` | Update alert status (OPEN → RESOLVED) |
| GET | `/anomalies` | Anomalous windows query |
| POST | `/pipeline/upload-log` | Upload a log CSV/Excel and trigger the ML pipeline (in E9 mode also raw logon/USB event files) |
| GET | `/pipeline/status/{job_id}` | Poll background job status |
| POST | `/pipeline/upload-emails` | Upload email CSV for ingestion |
| GET | `/users/{user_id}/email-analyses` | Per-user email analysis history |
| GET | `/users/{user_id}/email-analyses/{batch_date}/emails` | Interesting emails for batch |
| GET | `/email-analyses` | All email analysis results |
| GET | `/email-analyses/batches` | Available email analysis batch dates |
| GET | `/email-analyses/policy` | Serve the security policy document |
| POST | `/stream/events` | E9 mode: add raw events; score windows as they close (admin only) |
| POST | `/stream/flush` | E9 mode: close and score all open windows (admin only) |
| GET | `/stream/status` | Model mode and live-scoring state (admin only) |

---

## 6. ML Pipeline — Phase 1: Batch Behavioral Analysis

**File:** `app/services/batch_pipeline.py`

The ML pipeline is triggered by `POST /pipeline/upload-log` and executed in a background thread. It processes one week's worth of behavioral log data through six sequential steps.

### 6.1 Pipeline Overview (6 Steps)

```
CSV Log File
     │
     ▼ Step 1: Load & Validate
     │  - Read CSV/Excel
     │  - Map employee_id → UUID
     │  - Parse timestamps
     │
     ▼ Step 2: Feature Engineering
     │  - Aggregate to user-hour windows
     │  - Compute 10 behavioral features
     │  - Write to features.user_behavior_features
     │
     ▼ Step 3: ML Inference (V6)
     │  - Contextual segmentation (Shift × Role)
     │  - HDBSCAN fit-predict per context
     │  - Global Isolation Forest scoring
     │  - Compute hybrid risk_score
     │
     ▼ Step 4: Persist Risk Scores
     │  - Bulk INSERT into security.risk_scores
     │
     ▼ Step 5: Alert Threshold Check
     │  - Count anomalous batches in 60-day window
     │  - If ≥ 3 anomalous batches: raise OPEN alert
     │
     ▼ Step 6: Email RAG Pipeline (async)
        - Select top 5% anomalous users
        - Retrieve anomalous-window emails
        - LLM analysis against policy
        - Store verdict in security.email_analysis_results
```

### 6.2 Step 1 — Data Ingestion & Validation

**Required columns (V6, pre-aggregated):** `user_id`, `timestamp`, `logon_count`, `logoff_count`, `unique_pcs`

**Raw event files (E9 mode only):** `user_id, timestamp, pc, activity` or CERT's `date, user, pc, activity`, where `activity` is Logon, Logoff, Connect or Disconnect (USB). See Section 6.8. In E9 mode, pre-aggregated files still go through V6.

The input `user_id` column contains **alphanumeric employee IDs** (e.g., `EMP-001`), which must be mapped to database UUID identifiers. This is done via a single batch SQL query:

```python
cur.execute(
    f"SELECT user_id, employee_id FROM core.users WHERE employee_id = ANY(ARRAY[{placeholders}])",
    employee_ids,
)
id_map = {row["employee_id"]: str(row["user_id"]) for row in cur.fetchall()}
df["user_id"] = df["user_id"].map(id_map)
df = df.dropna(subset=["uuid"])  # Drop unmapped employees
```

Rows with unparseable timestamps or unmapped employee IDs are silently dropped with a logged count, maintaining pipeline resilience.

### 6.3 Step 2 — Feature Engineering

**File:** `app/services/feature_engine.py`

Raw per-event data is first aggregated to **user-hour windows**:

```python
agg = df.groupby(["user_id", "window_start", "hour"], as_index=False).agg(
    logon_count=("logon_count", "sum"),
    logoff_count=("logoff_count", "sum"),
    unique_pcs=("unique_pcs", "max"),
)
```

Then, for each user-hour window, **per-user historical baselines** are built from that user's **previous** 20 windows only (stored history plus earlier windows in the same upload). The current window is never part of its own baseline. This "causal" contract (since Dec 19, 2026) matches how the Isolation Forest was retrained, and it is what makes the features usable on live data. The earlier version computed 8 of 10 features differently from the research notebooks, and the research V5/V6 notebooks used whole-period statistics that look ahead in time:

```python
SELECT user_id, window_start, logon_count, unique_pcs
FROM features.user_behavior_features
WHERE user_id = ANY(...)
ORDER BY user_id, window_start DESC
LIMIT 20
```

**The 10 Behavioral Features** are computed for each window:

| Feature | Formula / Logic | Captures |
|---------|-----------------|---------|
| `z_logon` | `max(0, logon_count - avg_logon) / std_logon` | Spike in login activity |
| `z_pcs` | `max(0, unique_pcs - avg_pcs) / std_pcs` | Spike in device usage |
| `logon_deviation` | `max(0, logon_count - avg_logon)` | Raw login excess |
| `device_deviation` | `max(0, unique_pcs - avg_pcs)` | Raw device excess |
| `device_ratio` | `max(0, (unique_pcs / (avg_pcs+1)) - 0.5)` | Normalized device spread |
| `burst_score` | `max(0, (logon_count / (avg_logon+1)) - 0.5)` | Velocity of login bursts |
| `hour_deviation` | `max(0, cyclical_hour_distance(hour, mean_activity_hour) - 2.0)` | Temporal deviation from normal hours |
| `session_gap` | Deviation from typical inter-session interval | Unusual timing gaps |
| `logon_logoff_ratio` | `logon_count / (logoff_count + 1)` | Incomplete session anomaly |
| `night_activity_flag` | `bool(22 ≤ hour ≤ 6)` | After-hours indicator |

**Statistical floor for `_safe_mean_std`:**

```python
floor = max(1.0, abs(mean) * 0.35)
std = std if std > floor else floor
```

This prevents division-by-zero and over-sensitivity for users with very consistent (low-variance) baseline behavior. The 35% floor is a heuristic preventing false alarms for users who have had only 1–2 historical records.

**Cyclical hour distance:**
```python
def _cyclical_hour_dist(h1, h2):
    direct = abs(h1 - h2)
    return min(direct, 24 - direct)
```

This correctly handles the 23:00 → 01:00 boundary (distance = 2, not 22).

### 6.4 Step 3 — ML Inference (V6 Pipeline)

**File:** `app/services/inference.py`

#### Shift Classification

Each window is assigned a shift label:
- **Day:** 09:00–16:59
- **Evening:** 17:00–21:59
- **Night:** all other hours (22:00–08:59)

#### Role Group Fetching

User role names are fetched from `core.roles` and normalized to lowercase. This creates behavioral context groups (e.g., "analyst", "engineer", "manager").

#### HDBSCAN Contextual Clustering

For each `(shift, role_group)` combination with ≥ 100 windows, HDBSCAN is fitted:

```python
min_cluster_size = min(50, max(5, int(len(subset) * 0.05)))
min_samples = max(2, int(min_cluster_size * 0.2))

clusterer = HDBSCAN(
    min_cluster_size=min_cluster_size,
    min_samples=min_samples,
    metric="euclidean",
    cluster_selection_method="eom"  # Excess of Mass
)
labels = clusterer.fit_predict(X_scaled)
probabilities = clusterer.probabilities_
```

**Why HDBSCAN over K-Means?**
- K-Means requires pre-specifying cluster count `k`, which is unknown for behavioral data
- HDBSCAN naturally identifies **noise points** (label = -1) — these are the most anomalous windows
- HDBSCAN provides **membership probability** per point, which feeds directly into the risk formula
- `cluster_selection_method="eom"` (Excess of Mass) selects stable, persistent clusters — appropriate for finding dense behavioral baselines

**Dynamic parameter scaling:** `min_cluster_size = max(5, 5% of group size)` ensures that the model scales correctly from small (weekly) to large (quarterly) batches.

**Groups < 100 windows** are assigned `label=0, probability=1.0, is_noise=False` (conservative default: assume normal for thin contexts).

#### Feature Scaling

`RobustScaler` is fit independently per context group:

```python
scaler = RobustScaler()
X_scaled = scaler.fit_transform(X.values)
```

Using per-group scaling ensures features are normalized relative to the typical behavior of that specific context (e.g., Day/Analyst group), not the global average across all roles and shifts.

#### V6 Hybrid Risk Score

```python
risk_score = (hdbscan_label == -1).astype(int) * 0.6 + (1.0 - cluster_probability) * 0.4
risk_score = clip(risk_score, 0.0, 1.0)
```

| Condition | Risk Score | Interpretation |
|-----------|-----------|----------------|
| HDBSCAN noise (label=-1) | 0.6 + (0.4 × uncertainty) | Definitively anomalous window |
| Cluster member, low confidence (prob=0.3) | 0.0 + (0.4 × 0.7) = 0.28 | Borderline cluster membership |
| Cluster member, high confidence (prob=0.95) | 0.0 + (0.4 × 0.05) = 0.02 | Very normal behavior |

#### Risk Level Thresholds

```
risk_score ≥ 0.80 → HIGH
risk_score ≥ 0.68 → ELEVATED
risk_score ≥ 0.50 → GUARDED
risk_score <  0.50 → LOW
```

```python
anomaly_flag = risk_score > 0.6
```

#### Global Isolation Forest (Secondary Signal)

The **pre-trained causal** Isolation Forest (retrained Dec 2026 on 3,366,264 causal windows from 4,000 CERT r6.2 users, contamination 0.06, with a StandardScaler) is applied globally across all windows:

```python
iso = get_model()
global_scaler = get_scaler()
X_global_scaled = global_scaler.transform(X_global.values)
df["if_score"] = iso.decision_function(X_global_scaled_df)
df["if_anomaly"] = iso.predict(X_global_scaled_df) == -1
```

The IF score provides a **global perspective** independent of contextual grouping, complementing HDBSCAN's local density analysis. In V6, `anomaly_flag` comes from the HDBSCAN risk score alone; the IF result is stored as a diagnostic (`if_score`, `if_anomaly`). On ground truth the IF was the stronger of the two signals (Section 16).

### 6.5 Step 4 — Risk Score Persistence

All scored windows are bulk-inserted using `psycopg2.extras.execute_values` with `page_size=2000` for optimal throughput:

```python
execute_values(cur, """
    INSERT INTO security.risk_scores
      (user_id, batch_date, window_start, shift, role_group,
       cluster_id, hdbscan_label, is_noise, if_score, risk_score,
       risk_level, anomaly_flag, alert_flag, feature_vector,
       cluster_probability, if_anomaly)
    VALUES %s
""", records, page_size=2000)
```

The `feature_vector` is stored as JSONB for explainability — analysts can inspect exactly which feature values caused a window to be flagged.

### 6.6 Step 5 — Alert Threshold Engine

The alert engine implements a **persistence-based alerting** strategy — a user must exhibit anomalous behavior across multiple batches before an alert is raised:

```python
ALERT_ANOMALY_DAYS = 3   # Minimum anomalous batches required
ALERT_WINDOW_DAYS  = 60  # Rolling lookback window
```

For each user in the current batch:

```sql
SELECT user_id, COUNT(DISTINCT batch_date) AS anomaly_days
FROM security.risk_scores
WHERE user_id = ANY(...)
  AND batch_date >= (current_date - 60 days)
  AND anomaly_flag = TRUE
GROUP BY user_id
```

If `anomaly_days ≥ 3`: an OPEN alert is raised (if no existing OPEN alert for that user).

**Justification:** Single-batch anomalies can be caused by legitimate exceptional activity (system maintenance, project sprints). Requiring 3 anomalous batches within 60 days dramatically reduces false positives while remaining sensitive to sustained behavioral changes characteristic of insider threats.

### 6.7 Step 6 — Email RAG Analysis (Asynchronous)

After the core ML pipeline commits, the email RAG pipeline is triggered for the top 5% of anomalous users. This is intentionally non-blocking — email pipeline failures do not cause the main pipeline to fail:

```python
try:
    from app.services.email_pipeline import run_email_pipeline_for_batch
    email_summary = run_email_pipeline_for_batch(batch_date, df_scored)
except Exception as e:
    logger.error("Failed to run email RAG pipeline in batch: %s", e)
```

### 6.8 E9 Model Mode (Raw Events, USB, Live Scoring)

**Files:** `app/services/e9_scorer.py`, `app/services/batch_pipeline.py`, `app/api/routes.py`. **Switch:** `BEHAVIORGUARD_MODEL=e9` (default `v6`, which is unchanged).

E9 keeps the project's architecture (causal per-user features, Isolation Forest, shift/role context, HDBSCAN) and changes what goes in and how the scores are combined:

| Part | E9 |
|------|----|
| Input | Raw logon/logoff **and USB connect/disconnect** events. Windows include hours that have only USB activity |
| Features | The 10 causal features plus 8 new causal ones: `new_pc_logons`, `foreign_pc`, `hour_rarity`, `weekend_rarity`, `usb_connects`, `usb_rarity`, `usb_day_burst`, `usb_offhours` |
| Detectors | Isolation Forest; "V3" KMeans peer groups per shift (from each user's first 60 days) with an IF per group; HDBSCAN per Shift × Role fitted once offline and applied with `approximate_predict` |
| Combination | `score = max(rank(GBM), rank(0.3·rank(IF) + 0.7·rank(V3)))`, ranks taken against the training-score distribution |
| Alerting | One alert per user per day (the day's highest window) at a fixed budget, default about 50 alerts per day per 1,000 users (`BEHAVIORGUARD_E9_BUDGET`) |
| Model files | `notebooks/models/e9_release/` (5 parts, sha256-checked and reassembled at load; built with scikit-learn 1.3.2 to match the app) |

**Live scoring.** `POST /stream/events` updates per-user state for each event. A user-hour window closes when event time passes the top of the hour, and it is scored at once. Events older than the current hour are ignored. `POST /stream/flush` closes all open windows. Batch uploads use the same code, so a stream replay and a batch upload of the same events give identical scores. In a test with the app (60 demo users, 7,457 windows) they matched exactly, and each 200-event call took about 0.12 s. Stream state is kept in one process and saved to `data/e9_state/state.pkl`, so E9 mode should run with a single API worker.

**Model swap.** Refitting is offline and periodic. The models, the rank arrays and the thresholds must be rebuilt and replaced together.

---

## 7. ML Pipeline — Phase 2: Email Analysis via RAG

**File:** `app/services/email_pipeline.py`

This pipeline applies **Retrieval-Augmented Generation (RAG)** principles to corporate email analysis. Rather than using a vector database, it uses **structured policy document parsing** and gives the model the **whole policy**, which is small enough to fit in one prompt.

### 7.1 Email Ingestion & Preprocessing

Email events are loaded from `events.email_events` for the user's anomalous windows:

```sql
SELECT e.*
FROM events.email_events e
JOIN security.risk_scores r ON r.user_id = e.user_id
  AND e.email_date >= r.window_start
  AND e.email_date < r.window_start + INTERVAL '1 hour'
WHERE r.user_id = %s AND r.batch_date = %s AND r.anomaly_flag = TRUE
```

This temporal join ensures only emails sent **during anomalous hours** are considered — correlating email activity with the ML-detected behavioral anomalies.

### 7.2 Email Risk Scoring & Filtering

A lightweight rule-based filter (`filter_interesting_emails`) assigns a `email_risk_score` to each email:

| Signal | Points |
|--------|--------|
| Has attachments (`attachment_count > 0`) | +1 |
| External recipient (not @dtaa.com) | +2 |
| Content contains security keywords | +3 |

**Security keywords:** `customer`, `export`, `database`, `pricing`, `confidential`, `repository`, `archive`, `source code`, `supplier`, `design`, `document`, `records`, `historical`, `transfer`, `backup`

Only emails with `email_risk_score ≥ 3` are passed to the LLM. This pre-filter:
1. Reduces LLM API costs (fewer tokens)
2. Focuses the model's attention on genuinely suspicious content
3. Prevents noise from routine internal emails

### 7.3 Policy Document Parsing

The `data/dtaa_security_privacy_policy.md` file is parsed into a structured dictionary using regex pattern matching for `## N. Section Name` headings:

```python
match = re.match(r"^##\s+\d+\.\s+(.*)$", line)
policy_dict = {section_name: section_content}
```

This produces a dictionary of `{section_name: full_text}` entries, all of which are given to the model.

### 7.4 Prompt Structure

One LLM call judges the emails against the whole policy:

| Message | Content |
|---------|---------|
| System | Audit rules, verdict definitions, output format and all policy sections |
| User | The filtered emails as JSON: date, subject, recipients, body, attachment count and whether a recipient is external |

**Why separate messages?** The person being audited wrote the emails, so they are treated as untrusted data. The rules tell the model to ignore instructions inside emails and never to return `Normal` when an email addresses the reviewer.

**Why the whole policy?** It is about 4,000 tokens, which costs about US$0.0004 per user on `gpt-6-luna`. Until December 2026, a first LLM call picked sections by title. That call sometimes missed a needed section and did not improve the verdicts in testing, so it was removed.

### 7.5 LLM Call with Structured Output

```python
llm = ChatOpenAI(
    model="gpt-6-luna",
    temperature=0,
    reasoning_effort="none",
    model_kwargs={"response_format": {"type": "json_object"}},
)
```

**`temperature=0`** makes outputs more repeatable, which matters when analysts need to audit a verdict. `gpt-6-luna` accepts it only when **`reasoning_effort`** is `"none"`.

**`response_format={"type": "json_object"}`** forces the model to return structured JSON, avoiding markdown formatting issues and simplifying parsing.

### 7.6 Verdict Categories & Output Format

```json
{
  "verdict": "Flagged",
  "policy_sections_used": ["Data Classification", "Acceptable Use of Corporate Email"],
  "explanation": "The employee sent 3 emails with confidential pricing data to external recipients outside @dtaa.com..."
}
```

| Verdict | Meaning |
|---------|---------|
| `Normal` | No meaningful violations; behavior is within acceptable norms |
| `Flagged` | Clear policy violations or strong evidence of suspicious activity |
| `Human Review Required` | Inconclusive; multiple interpretations possible; human judgment needed |

The three-tier verdict system balances automation with human oversight — "Human Review Required" acts as a confidence-aware fallback that prevents the system from making high-stakes decisions under uncertainty.

---

## 8. Model Architecture & ML Design Decisions

### 8.1 Feature Set (10 Behavioral Features)

The 10 features capture five behavioral dimensions:

| Dimension | Features |
|-----------|---------|
| Login Volume Anomaly | `z_logon`, `logon_deviation` |
| Device Usage Anomaly | `z_pcs`, `device_deviation`, `device_ratio` |
| Activity Velocity | `burst_score` |
| Temporal Anomaly | `hour_deviation`, `night_activity_flag` |
| Session Pattern | `session_gap`, `logon_logoff_ratio` |

All features are **non-negative by construction** (using `max(0, ...)`) and normalized against individual user history — not global averages. This makes the model **user-specific** rather than comparing all users against a single baseline.

### 8.2 HDBSCAN Clustering

**HDBSCAN** (Hierarchical Density-Based Spatial Clustering of Applications with Noise) was selected as the primary detector after an iterative research and experimentation process across 7 notebook versions (V0–V6).

**Key properties leveraged:**
- **No k specification:** Unlike K-Means, no need to predefine cluster count
- **Noise labels (-1):** Points that don't belong to any dense cluster are labeled -1, which directly maps to the anomaly signal
- **Membership probability:** Each cluster member has a soft membership score (0–1), enabling gradient risk scoring
- **`cluster_selection_method="eom"`:** Excess of Mass selects flat, well-separated clusters — appropriate for extracting stable behavioral baselines

**Contextual segmentation rationale:** Running HDBSCAN separately per `(Shift, Role)` group ensures comparisons are made between users doing similar work at similar times. Comparing a night-shift security guard's login patterns against day-shift analysts would produce meaningless anomaly signals.

### 8.3 Isolation Forest (Global)

The pre-trained **Isolation Forest** (1.8 MB serialized model, 191 KB scaler) provides a complementary global anomaly signal:

- Trained on historical data from all users/shifts/roles
- Applied to the entire current batch
- Outputs `if_score` (decision function value) and binary `if_anomaly`
- Does **not** control `risk_score` or `anomaly_flag` — stored for reference and future ensemble work

**Why keep IF as a secondary signal?** HDBSCAN's fit-predict on each weekly batch may miss anomalies if the entire batch is anomalous (no dense normal cluster to compare against). The pre-trained IF model provides a stable historical baseline that is immune to this batch-level contamination issue. The evaluation (Section 16) found the IF to be the stronger detector, and HDBSCAN results to depend on which users are in the upload. E9 therefore uses the IF as a main input and fits HDBSCAN once, offline.

### 8.4 V6 Hybrid Risk Score Formula

```
risk_score = noise_indicator * 0.6 + (1 - cluster_probability) * 0.4
```

Weight rationale:
- **0.6 (60%)** for HDBSCAN noise status: Being labeled as noise is a strong, discrete signal deserving majority weight
- **0.4 (40%)** for cluster uncertainty: Even within-cluster, low membership probability indicates borderline behavior worth tracking

The formula produces a continuous [0, 1] risk score where:
- **1.0 = maximally anomalous** (noise point + 0% membership confidence)
- **0.0 = maximally normal** (cluster member + 100% confidence)

### 8.5 Model Artifact Management (Singleton Pattern)

**File:** `app/core/model_loader.py`

```python
_lock = threading.Lock()
_model = None
_scaler = None
_loaded = False

def _load_artifacts():
    global _model, _scaler, _feature_list, _loaded
    if _loaded:
        return
    with _lock:
        if _loaded:            # Double-checked locking
            return
        _model = joblib.load(model_path)
        _scaler = joblib.load(scaler_path)
        _loaded = True
```

**Double-checked locking** ensures the model is loaded exactly once even under concurrent requests. The `threading.Lock()` prevents a race condition where two requests simultaneously find `_loaded=False` and both try to load from disk.

The models are loaded **lazily** (on first use, not at import time) and persist in memory for the server's lifetime — avoiding repeated disk I/O for every pipeline run.

### 8.6 Model Version History (V0–V6)

| Version | Key Approach | Improvement |
|---------|-------------|-------------|
| V0 | Basic Isolation Forest | Baseline implementation |
| V1 | Per-user feature normalization | Added historical baseline context |
| V2 | K-Means + per-cluster IF | Introduced contextual clustering |
| V3 | Shift-segmented K-Means + per-cluster IF | Added temporal context (saved as pkl models) |
| V4 | Random Forest validation layer | Added supervised validation |
| V5 | HDBSCAN + global IF hybrid | Replaced K-Means with density-based clustering |
| V6 | HDBSCAN (shift+role context) + global IF | Paper model; added role-group segmentation |
| V6 causal (Dec 2026) | Same as V6, with causal app features and a retrained causal IF | **Default app model** |
| E9 (Dec 2026) | IF + V3 peer groups + offline HDBSCAN + GBM combiner, USB events, user-day alerts, live scoring | Optional (`BEHAVIORGUARD_MODEL=e9`); best on held-out CERT data |

The original V3 cluster models (K-Means per shift + per-cluster Isolation Forests) are still present in `notebooks/models/` but are not used by V6. On ground truth, the V3 idea was the strongest single detector, so E9 brings back a retrained version of it.

---

## 9. Asynchronous Job Management

**In-process job store (thread-safe):**

```python
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()
```

When a log file is uploaded (`POST /pipeline/upload-log`):
1. A UUID job ID is generated
2. Job metadata is stored in `_jobs` with `status="queued"`
3. `background_tasks.add_task(_run_pipeline_job, ...)` schedules execution in FastAPI's thread pool
4. The endpoint returns immediately with the job ID

The client polls `GET /pipeline/status/{job_id}` to check:
- `"queued"` → Waiting to start
- `"running"` → Pipeline executing
- `"complete"` → Done; `summary` field contains results
- `"failed"` → Error; `error` field contains message

**Justification:** The ML pipeline takes 10–60 seconds to process a weekly batch (feature engineering + HDBSCAN clustering + DB writes). Blocking an HTTP request for this duration would time out clients and create a poor UX. The background task pattern allows the frontend to show a progress indicator while the pipeline runs.

**Limitation:** The `_jobs` dictionary is in-process memory. A server restart loses all job state. For production, Redis or a persistent job queue (Celery, RQ) would be appropriate.

---

## 10. Alert Generation Logic

Alert generation uses a **sliding window, persistence-based threshold**:

```
ALERT_ANOMALY_DAYS = 3    (minimum anomalous batches)
ALERT_WINDOW_DAYS  = 60   (rolling lookback window)
```

**De-duplication:** `INSERT ... WHERE NOT EXISTS (SELECT 1 FROM alerts WHERE user_id = ... AND status = 'OPEN')` ensures only one active alert exists per user at a time.

**Alert lifecycle:**
1. **OPEN** — Created when persistence threshold is met
2. **RESOLVED** — Updated by analyst after investigation (`PATCH /alerts/{alert_id}`)

**Risk Level Function:**
```python
def resolve_risk_level(risk_value: float) -> str:
    if risk_value >= 0.8:  return "HIGH"
    if risk_value >= 0.68: return "ELEVATED"
    if risk_value >= 0.5:  return "GUARDED"
    return "LOW"
```

These thresholds come from the V6 notebook. They were not re-validated on ground truth. The evaluation found that the "3 anomalous days in 60/120" rule alerted most users in the demo and in CERT replays (for example 74% of users in E5), so it is a weak filter.

**E9 alerting.** In E9 mode, an alert is created when a user-day's highest window score passes the budget threshold. As in V6, one OPEN alert per user is kept, and analysts close it with `PATCH /alerts/{alert_id}`.

---

## 11. Deployment Architecture

### 11.1 Docker & Docker Compose

Three containers orchestrated by `docker-compose.yml`:

| Service | Image | Port | Role |
|---------|-------|------|------|
| `db` | `postgres:15-alpine` | 5433:5432 | Local PostgreSQL (dev only) |
| `backend` | Custom (Dockerfile) | 8000:8000 | FastAPI application |
| `frontend` | Custom (Vite+Nginx) | 3000:80 | React SPA with Nginx reverse proxy |

**Container health check:** The `db` service uses `pg_isready -U postgres -d behavior_guard_ai` to signal readiness before the backend starts (`depends_on: condition: service_healthy`).

The database password is read from `.env` (`DB_PASSWORD`); `docker compose` refuses to start without it.

**ML model artifacts** are baked into the backend image at build time:
```dockerfile
COPY notebooks/models/ ./notebooks/models/
COPY notebooks/artifacts/ ./notebooks/artifacts/
```

### 11.2 Entrypoint Bootstrap Sequence

`entrypoint.sh` orchestrates the container startup:

1. **Wait for PostgreSQL** — Retry loop (30 attempts × 1.5s) using psycopg2
2. **Start Uvicorn** — Non-blocking (`&`)
3. **Run migrations** — `python setup_db.py &` (parallel with server start)
4. **Seed demo data** — `python seed_demo_data.py &` (if `SEED_DEMO_DATA=true`)
5. **Wait on Uvicorn PID** — Container stays alive as long as the API server runs

**Idempotent migration runner (`setup_db.py`):**
- Checks if all required tables exist with correct schema before running migrations
- If schema is correct: **fast-path skip** (avoids re-running 8 SQL files)
- If schema is incomplete: runs all `DB M*.sql` files in sorted order
- Non-critical errors (table already exists, permission denied on cloud DB) are ignored
- A custom state machine parses SQL (handles dollar-quoted PL/pgSQL functions correctly)

### 11.3 Configuration & Model Switch

The system runs locally with Docker Compose (see `DEPLOYMENT.md`). The earlier hosted demo (Supabase database, Render backend, Vercel frontend) and its configuration files were removed in December 2026.

| Variable | Default | Purpose |
|----------|---------|---------|
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` | localhost, 5433, behavior_guard_ai, postgres | Database location |
| `DB_PASSWORD` | none (required) | Database password, from `.env` |
| `DB_SSLMODE` | prefer | psycopg2 SSL mode |
| `BEHAVIORGUARD_MODEL` | v6 | `v6` (default) or `e9` |
| `BEHAVIORGUARD_E9_BUDGET` | 50 | E9 alerts per day per 1,000 users |
| `BEHAVIORGUARD_E9_BUNDLE`, `BEHAVIORGUARD_E9_STATE` | `notebooks/models/e9_release/e9_release.joblib`, `data/e9_state/state.pkl` | E9 model and live-state files |
| `OPENAI_API_KEY`, `OPENAI_MODEL_NAME` | none, gpt-6-luna | Email stage only |

---

## 12. Security Design

| Layer | Mechanism | Notes |
|-------|-----------|-------|
| Authentication | Bearer token (random 32-byte URL-safe) | Stateful DB session; 12hr expiry |
| Authorization | Every endpoint calls `get_current_admin()` | No unauthenticated access to any data |
| Password Storage | SHA-256 hash | **Should be upgraded to bcrypt/Argon2id in production** |
| DB Queries | Parameterized queries (`%s` placeholders) | Prevents SQL injection |
| DB Transport | `sslmode` from `DB_SSLMODE` (default prefer) | Set `require` for any remote database |
| CORS | Permissive `*` (dev) | Should restrict to known origins in prod |
| Statement Timeout | 25 seconds via `options` | Prevents runaway queries |
| File Upload | Extension whitelist (.csv, .xlsx, .xls) | Prevents arbitrary file execution |
| Job State | In-process dict | Lost on restart; acceptable for current scale |
| Secret Management | `.env` file + Docker env vars | `.gitignore`d. Since Dec 2026 no credentials are hard-coded; an older local password remains in git history and should be rotated |

---

## 13. Data Flow Diagram

```
Administrator uploads weekly log.csv
           │
           ▼
    POST /pipeline/upload-log
           │
     ┌─────┴──────┐
     │  Auth Check │
     └─────┬──────┘
           │ (saved to data/daily_logs/)
           │
     ┌─────▼──────────────────────────────────────┐
     │          Background Thread                  │
     │                                             │
     │  1. Load CSV → map employee_id → UUID       │
     │  2. Aggregate to user-hour windows           │
     │  3. Fetch 20-record history per user         │
     │  4. Compute 10 features per window           │
     │  5. Write to features.user_behavior_features │
     │  6. Segment by Shift × Role                  │
     │  7. HDBSCAN per segment (≥100 windows)       │
     │  8. Global IF scoring on all windows         │
     │  9. Compute risk_score = noise*0.6 + (1-p)*0.4 │
     │ 10. Bulk INSERT security.risk_scores         │
     │ 11. Alert threshold check (60d rolling)      │
     │ 12. Commit transaction                       │
     │ 13. Email RAG for top 5% anomalous users     │
     │     a. Fetch emails at anomalous windows     │
     │     b. Filter: score ≥ 3 (attach/ext/kw)    │
     │     c. Parse policy.md → section dict        │
     │     d. LLM call: judge against whole policy  │
     │     e. Insert security.email_analysis_results│
     └─────────────────────────────────────────────┘
           │
           ▼
     GET /pipeline/status/{job_id}
     → {status: "complete", summary: {...}}
```

In E9 mode, steps 2–11 are replaced by: build hourly windows from raw logon/USB events → 18 causal features → IF, V3 and offline-HDBSCAN scores → combiner → user-day alert check. Live events take the same path through `POST /stream/events`, one closed hour at a time.

---

## 14. API Reference Summary

### Dashboard Endpoint — Performance-Optimized Single Query

`GET /dashboard/summary` returns all dashboard data in a **single PostgreSQL query** using multiple CTEs:

```sql
WITH org_metrics AS (...),
     risk_bands AS (...),
     user_risk AS (...),
     user_alerts AS (...),
     user_rollup AS (...),
     top_users AS (...),
     recent_alerts AS (...),
     dept_rollup AS (...),
     weekly_trends AS (...)
SELECT json_build_object(
    'totals', ...,
    'risk_distribution', ...,
    'top_users', ...,
    'recent_alerts', ...,
    'department_rollup', ...,
    'weekly_trends', ...
) AS payload
```

**Justification:** Consolidating all dashboard metrics into one round-trip dramatically reduces latency compared to individual endpoint calls. PostgreSQL's query planner can optimize the CTE joins efficiently, and the result is a single JSON object ready for the frontend.

### User Risk Profile Query

`GET /users` uses a multi-CTE query with `DISTINCT ON` for efficient latest-record retrieval:

```sql
WITH latest_risk AS (
    SELECT DISTINCT ON (r.user_id)
        r.user_id, r.risk_score, r.risk_level, r.window_start
    FROM security.risk_scores r
    ORDER BY r.user_id, r.window_start DESC
),
risk_stats AS (...),
alert_stats AS (...)
SELECT u.*, ...
FROM core.users u
LEFT JOIN latest_risk lr ON ...
LEFT JOIN risk_stats rs ON ...
LEFT JOIN alert_stats al ON ...
ORDER BY open_alert_count DESC, latest_risk DESC
```

Users are sorted by open alert count first (most critical at top), then by risk score — providing an immediately actionable view for analysts.

---

## 15. Design Trade-offs & Research Justifications

### 15.1 Unsupervised vs. Supervised Learning

**Decision (V6):** Unsupervised models (HDBSCAN + Isolation Forest) with no labeled training data.

**Justification:** Insider threat datasets are inherently label-scarce. Obtaining ground-truth labels for anomalous employees requires confirmed historical incidents, which are rare and legally sensitive. Unsupervised approaches allow deployment on any organization's data without requiring a labeled incident corpus.

**E9 update:** E9 adds a small supervised combiner trained on the labeled CERT r4.2 insiders, which raised held-out recall the most. To avoid depending only on the attack types it was trained on, the final score is the maximum of the combiner and a purely unsupervised IF/V3 score.

### 15.2 Batch vs. Real-Time Processing

**Original decision (V6):** Weekly batch processing, because HDBSCAN was refit on every batch and cannot process events incrementally.

**Update (E9):** Fitting HDBSCAN once offline and applying it with `approximate_predict` removes that constraint. Per-user state is updated per event (about 7 µs), and each closed hour is scored in a median of 45 ms. Replaying CERT r5.2 test users, 99.3% of window scores matched the batch results with the same recall. Alerts arrive within about an hour, with no Kafka/Flink needed at this scale. Model refits remain periodic and offline.

### 15.3 LLM Integration vs. Keyword-Only Email Analysis

**Decision:** LLM-based policy analysis for email review, not just keyword matching.

**Justification:** Keywords produce high false-positive rates (e.g., "transfer" appears in legitimate financial discussions). The LLM can apply **contextual reasoning**: distinguishing "customer transfer" (routine billing) from "I'm transferring all customer data to my personal drive" (exfiltration). The policy-grounded approach also makes verdicts **explainable and auditable** — analysts see exactly which policy sections were violated.

### 15.4 Stateful Sessions vs. JWT

**Decision:** Database-backed session tokens instead of JWTs.

**Justification:** JWT-based authentication cannot be revoked before expiry without a blocklist. For a security operations platform, immediate session invalidation on logout or account suspension is critical. DB-backed sessions provide instantaneous revocation at the cost of one DB lookup per request.

### 15.5 Flat Tables vs. Partitioned Tables

**Decision:** Migrated from range-partitioned tables (M5–M7) to flat tables (M8).

**Justification:** PostgreSQL partitioning benefits materialize at very large scales (hundreds of millions of rows). At weekly-batch scale with a few thousand users, flat tables with composite indexes achieve identical query performance while eliminating partition maintenance overhead and simplifying migration scripts.

### 15.6 Contextual Segmentation (Shift × Role)

**Decision:** Run HDBSCAN independently per (Shift, Role) group.

**Justification:** A security analyst working at 2 AM is unusual; a network operations engineer doing so is routine. Without role-aware segmentation, the model would incorrectly flag operations staff for night-shift activity. Contextual segmentation ensures anomaly detection is sensitive to role-specific behavioral norms.

---

## 16. Evaluation on CERT Ground Truth

The models were evaluated in Nov–Dec 2026 against the official answers of the CERT Insider Threat dataset (releases r4.2, r5.2 and r6.2). Full details are in `eval/docs/` and `eval/RESULTS*.md`.

**Held-out test for E9.** Training used r4.2 (70 insiders), validation used half of r5.2's users, and the test used the other half (1,000 users, 50 insiders), kept sealed from all E9 choices.

| Model (sealed r5.2 test half) | ROC-AUC (95% CI) | Recall at 5% of windows (95% CI) | Insiders caught at 5% |
|-------------------------------|------------------|----------------------------------|----------------------|
| **E9 final** | **0.93 (0.91–0.95)** | **0.62 (0.50–0.74)** | **49/49** |
| Frozen causal V6 Isolation Forest | 0.83 (0.80–0.86) | 0.20 (0.15–0.25) | 37/49 |
| HDBSCAN, frozen | 0.52 | 0 | 0/49 |

**User-day alerts (E9).** At about 57 alerts per day per 1,000 users, E9 caught 88% (80–94%) of malicious user-days and all 49 insiders with observable activity. The frozen IF caught 29% at the same budget. Precision stays low (about 0.9%), so every alert needs analyst triage.

**Findings that correct earlier claims:**
- On ground truth, HDBSCAN was the weakest detector (AUC 0.54 on r6.2, 0.78 pooled over 174 insiders, about chance when frozen). The Isolation Forest and the V3 peer-group model carried the signal.
- The V4 synthetic-injection labels were moved onto the wrong rows by an indexing bug, so detection rates measured on them are not meaningful.
- The paper's 11.8% hybrid rate is the share of windows flagged, not coverage. "2,763 clusters" is the count for the largest context; the total is about 23,700.
- Logon features alone cannot see USB data theft (CERT scenario 2). Adding USB events made it visible.
- The original email stage (GPT-4o-mini) flagged 70% of benign batches in a small test and was fooled by 6 of 10 prompt-injection emails.
- The December 2026 email stage (GPT-6 Luna, revised prompt) gave the expected verdict on 78 of 80 held-back synthetic cases, against 65 for the original. It kept all 50 routine batches as Normal and caught 10 of 10 injections in the older test, but its prompt was tuned on that test. The labels were made by AI models and not checked by a person (`eval/ragas/RESULTS_RAGAS.md`).
- The E9 test half was scored once for E9 and once more each for user-day alerting and the live-scoring check. It is held out, but not blind. The app's E9 copy was rebuilt for scikit-learn 1.3.2. On validation it is slightly lower than the evaluated build (49% vs 52% of malicious days at about 50 alerts/day/1,000 users).

---

## 17. Limitations & Future Work

### Current Limitations

| Limitation | Impact | Mitigation Potential |
|------------|--------|---------------------|
| SHA-256 password hashing (no salt) | Vulnerable to rainbow table attacks | Upgrade to bcrypt/Argon2id |
| In-process job store | Lost on server restart | Replace with Redis or PostgreSQL-backed queue |
| CORS `allow_origins=["*"]` | Any origin can call the API | Restrict to known frontend domains |
| No API rate limiting | Vulnerable to brute-force login | Add FastAPI rate-limit middleware |
| V6: HDBSCAN refit per batch | Results depend on who is in the upload; weak on ground truth | Use E9 mode (HDBSCAN fitted offline) |
| Synthetic evaluation data (CERT) | Real insiders and logs will differ | Pilot on real logs with analyst feedback |
| Low alert precision (about 1%) | Analyst workload | Triage with explanations and email/file context |
| Only logon and USB are model inputs | Web and file exfiltration not scored | Add file and web features |
| E9 live state is single-process | Only one API worker in E9 mode | Move state to a shared store |
| Email stage tested only on synthetic emails with AI-made labels | Accuracy on real mail and against new prompt injections is unknown | Human-labelled test set, stricter output checks |
| LLM errors are saved as "Human Review Required" | An outage looks like a verdict | Store a separate error status |
| Email analysis: OpenAI GPT-6 Luna only | Provider dependency | Abstract LLM provider; support local models (Ollama) |
| No audit logging | Security events not traceable | Implement `audit.action_logs` table |
| Single-admin model | No role hierarchy among analysts | Add analyst roles (read-only vs. managing) |

### Future Enhancements

1. **Faster alerts** — Score the still-open window on each event (hourly live scoring is implemented in E9 mode; per-event scoring is untested)
2. **Make E9 the default** — after running it alongside V6 for a while (a learned combiner of detector ranks is already part of E9)
3. **Graph-based analysis** — Model employee communication networks (email → recipient graph) to detect unusual network topology changes
4. **Explainable AI (XAI)** — SHAP values for feature contribution visualization in the dashboard
5. **Federated deployment** — Support multi-tenant deployment with per-organization model isolation
6. **Automated retraining** — Scheduled refits of all E9 parts together, with a held-out recall check before each swap
7. **Model performance monitoring** — Track precision/recall proxies using analyst-resolved alerts as weak labels

---

*This document covers the backend implementation of BehaviorGuard-AI as of December 2026 (first written June 2026). All code references correspond to the repository at `Bhuvan1205/BehaviorGaurd-AI`.*
