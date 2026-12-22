# Repository map

```
.
├── README.md                    Project overview, key results, screenshots
├── backend_technical_report.*   Full backend technical report (.md, LaTeX .tex, compiled .pdf)
├── BehaviorGuard-Paper1.pdf     The published paper (see README §5 for later corrections)
├── CITATION.cff · CONTRIBUTING.md · DEPLOYMENT.md · .env.example
├── docker-compose.yml · Dockerfile · entrypoint.sh
│
├── app/                         FastAPI backend
│   ├── main.py                  App + lifespan (admin tables)
│   ├── api/routes.py            REST API: auth, dashboard, users, alerts, pipeline, email, /stream/*
│   ├── api/db.py                psycopg2 connection (all settings from env)
│   ├── core/model_loader.py     Thread-safe lazy loading of the causal Isolation Forest
│   └── services/
│       ├── feature_engine.py    10 causal per-user features (previous 20 windows)
│       ├── inference.py         V6: HDBSCAN per shift × role + IF diagnostic
│       ├── e9_scorer.py         E9: 18 features, IF + V3 + offline HDBSCAN + combiner, live state
│       ├── e10_scorer.py        E10 (default): daily ranker over logon, USB, file, email and web data
│       ├── batch_pipeline.py    Upload → features → model → risk scores → alerts → email stage
│       └── email_pipeline.py    Heuristic filter + policy-grounded LLM audit (RAG)
│
├── frontend/                    React + Vite + Tailwind analyst dashboard (served by Nginx in Docker)
├── Database/                    SQL migrations M1–M8 (six schemas)
├── setup_db.py · seed_demo_data.py   Schema runner and synthetic demo organization (60 fictional users)
│
├── notebooks/                   Research notebooks V0–V6 and saved app models
│   ├── V0.ipynb … V6.ipynb
│   ├── models/causal_*          Causal Isolation Forest used by the app (V6 mode)
│   ├── models/cluster_models/   V3 per-shift peer-group models (research)
│   ├── models/e9_release/       E9 model metadata + reassemble.py (the 99 MB parts are not in git)
│   └── models/e10_release/      E10 ranker used by the app (numeric arrays, 0.2 MB)
│
├── docs/
│   ├── ENGINEERING_JOURNEY.md   How the system was built and stress-tested
│   ├── ML_PROGRESS.md           Every model, every metric, with confidence intervals
│   ├── EVALUATION.md            Research questions, protocol, threats to validity, reproduction
│   ├── paper_notes/             Per-version research notes (V0–V7) and paper figures
│   └── images/                  UI screenshots (synthetic data) and result charts
│
├── eval/                        Evaluation suite (ground truth: CERT answer key)
│   ├── docs/                    Testing pipeline, all results E0–E9c (E10 is in RESULTS_E10.md), findings, fixes, data manifest
│   ├── scripts/                 e0_* … e10_* experiments; make_readme_charts.py, make_e10_charts.py
│   ├── results/                 Per-experiment metrics (JSON/CSV); row-level score files are not in git
│   ├── models/e9_release/       Evaluated E9 release notes + metadata (parts not in git)
│   ├── models/e10_release/      E10 daily ranker metadata (the 0.3 MB model file is not in git)
│   └── RESULTS*.md              Experiment write-ups
│
├── tools/                       Model training (train_causal_iforest.py), demo data generators,
│   │                            stream smoke test
│   └── dev/                     Ad-hoc database maintenance scripts used during development
├── data/                        Synthetic demo uploads (dataset1–3, demo_raw_events.csv) and policy document
└── paper_visuals/               Figures prepared for the paper
```

**Not in the repository:** raw CERT data (download from KiltHub, see `eval/docs/DATA_MANIFEST.md`), row-level score dumps, model binaries over 25 MB, and `.env`.
