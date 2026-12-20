# BehaviorGuard-AI

BehaviorGuard-AI is a User and Entity Behavior Analytics (UEBA) system for detecting insider threats. It learns how each employee
normally logs on and uses devices, flags hours that break their pattern or their peer group's, and adds a second check on their email.
It consists of a research pipeline (notebooks V0–V6), a deployed app (FastAPI backend, PostgreSQL, React dashboard, LLM email stage),
and an evaluation suite (`eval/`) that tests the models against the official CERT insider ground truth.

## Problem

Insiders already have valid credentials, so perimeter tools rarely see them. Malicious activity is rare, labels are scarce, and normal
behavior varies by person, role and time of day. The goal is to **not let malicious activity slip through while keeping false alarms manageable**.

## How it works

```
logon + USB events ──► per-user, per-PC state (past events only) ──► user-hour window, 18 causal features
                                                                         │
             ┌────────────────────────────┬─────────────────────────────┼─────────────────────────┐
             ▼                            ▼                             ▼                         │
   Isolation Forest (global)    V3: KMeans peer groups per shift   HDBSCAN per shift × role       │
                                  + IF per group                     (fitted offline, applied     │
                                                                      with approximate_predict)   │
             └──────────────┬─────────────┴──────────────┬──────────────┘                         │
                            ▼                            ▼                                        │
              unsupervised hybrid 0.3·IF + 0.7·V3    GBM combiner (detector ranks + features) ◄────┘
                            └──────────────┬─────────────┘
                                           ▼
                     window score = max(rank(GBM), rank(hybrid))
                                           ▼
                    at most one alert per user per day, at a fixed budget
                                           ▼
              explanation + email stage (heuristic filter → LLM policy check) → analyst
```

- **Features.** Ten behavioral features (logon and device z-scores and deviations, bursts, hour deviation, session gap, logon/logoff ratio,
  night flag) are computed from each user's previous 20 windows. Eight more cover new or someone else's PC, unusual hours and weekends for
  this person, and unusual USB use and USB bursts. All of them use past data only.
- **Context.** Shifts are day 09–16, evening 17–21 and night 22–08. Role groups come from LDAP. KMeans peer groups (k = 4 per shift) are built from each user's first 60 days.
- **Alerting.** Thresholds are set on training data for a chosen alert budget. The recommended budget is about 50 user-day alerts per day per 1,000 users.
- **Live or batch.** The same code scores a stream (windows close at the top of each hour) or a batch upload. Only refitting the models is periodic and offline.

## Results (CERT insider ground truth)

Trained on CERT r4.2 (70 insiders). Choices were made on half of the CERT r5.2 users. Results below are from the other, sealed half
(1,000 users, 50 insiders). Confidence intervals resample users.

| | Previous model (r6.2 IF) | Current model |
|---|---|---|
| ROC-AUC, user-hour windows | 0.83 | **0.93** (0.91–0.95) |
| Malicious windows caught at a 5% alert budget | 20% | **62%** (50–74%) |
| Malicious user-days caught at about 57 user-day alerts per day per 1,000 users | 29% | **88%** (80–94%) |
| Insiders caught at that budget | 39 of 49 | **49 of 49** |
| Live scoring | – | same recall as batch; 45 ms per hourly batch |

What the evaluation also found:
- HDBSCAN on its own is close to chance on real insiders. It now feeds the combiner rather than raising alerts.
- USB data theft is the hardest case (78% of days caught).
- Fewer than 1 in 100 alerts is real, so the explanation and email stages matter.
- The paper's V4 synthetic labels were shuffled by an index bug, and "2,763 clusters" counts only the largest context (the total is about 23,700).

Everything is documented in `eval/docs/`, with full numbers in `eval/RESULTS*.md`.

## Repository structure

```
app/                FastAPI backend: routes, feature_engine.py, inference.py, batch_pipeline.py, email_pipeline.py
frontend/           React dashboard, served by Nginx
Database/, setup_db.py, seed_demo_data.py   PostgreSQL schema and demo seeding
notebooks/          Research notebooks V0–V6, v4_pipeline.py (V3), models/ (saved app models)
tools/              train_causal_iforest.py and data generators
eval/               Evaluation suite
  docs/             Testing pipeline, results, findings, fixes (start here)
  scripts/          e0_* … e9c_* experiment scripts
  results/          Outputs per experiment (frozen_release/, e9/, …)
  models/e9_release Frozen current model (5 parts + reassemble.py, metadata, release notes)
  data_labels/      CERT r4.2/r5.2 logon, device, LDAP + official answers (with checksums)
paper_visuals/, BehaviorGuard-Paper1.pdf    Paper material
```

## Getting started

- **Run the app:** see `DEPLOYMENT.md` (Docker Compose, local). It needs PostgreSQL and a `DB_PASSWORD` in `.env`. An OpenAI key is optional and only used by the email stage.
- **Reproduce the evaluation:** see `eval/docs/01_TESTING_PIPELINE.md`, section 1.9.
- **Choose the model (switch).** The app still runs the V6 pipeline by default. Set `BEHAVIORGUARD_MODEL=e9` to use the
  improved E9 model. In E9 mode:
  - `POST /pipeline/upload-log` also accepts raw event files with columns `user_id, timestamp, pc, activity` (or CERT's
    `date, user, pc, activity`), where activity is Logon, Logoff, Connect or Disconnect (USB). Pre-aggregated window files
    still go through V6.
  - Live scoring: `POST /stream/events` takes event batches and scores each user-hour window as soon as it closes;
    `POST /stream/flush` closes all open windows; `GET /stream/status` shows the stream state. All need an admin login.
  - Other settings: `BEHAVIORGUARD_E9_BUDGET` (alerts per day per 1,000 users, default 50), `BEHAVIORGUARD_E9_BUNDLE`
    and `BEHAVIORGUARD_E9_STATE` (default `data/e9_state/state.pkl`).
  - The app's model copy is `notebooks/models/e9_release/` (rebuilt for scikit-learn 1.3.2, see its `metadata.json`).
    The evaluated copy is `eval/models/e9_release/` (scikit-learn 1.10, hdbscan 0.8.44); streaming prototype `eval/scripts/e9c_stream.py`.
  - Try it: upload `data/demo_raw_events.csv`, or replay it live with `tools/stream_smoke_test.py`.

## Data

This project uses the CERT Insider Threat Test Dataset (CMU SEI, via KiltHub), releases r4.2, r5.2 and r6.2, with the official answers file.
CERT is synthetic. Results describe its scripted insider scenarios, not a real organization. Raw data is not in version control.

## Limitations and next steps

- Scored inputs are logon and USB only. Email has its own stage, which still needs hardening against prompt injection. Web and file activity are not used.
- Alerts arrive within about an hour, because windows are hourly. Faster per-event scoring has not been tested.
- The combiner was trained on three CERT scenarios. Performance on other attack types is unknown.
- E9 mode keeps its stream state in one process and one file. Run a single API worker in E9 mode, or move the state to a shared store first.
- Next: make E9 the default once it has run alongside V6 for a while, harden the email stage, and schedule monthly refits with a held-out recall check.
