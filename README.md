# BehaviorGuard-AI

**Context-aware insider-threat detection (UEBA): behavioral anomaly detection on logon and USB activity, plus policy-grounded LLM review of the emails of high-risk users.**

![Python](https://img.shields.io/badge/Python-3.10-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![scikit-learn](https://img.shields.io/badge/scikit--learn-1.3.2-F7931E?logo=scikitlearn&logoColor=white)
![React](https://img.shields.io/badge/React-dashboard-61DAFB?logo=react&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-compose-2496ED?logo=docker&logoColor=white)
[![CI](https://github.com/Bhuvan1205/BehaviorGaurd-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/Bhuvan1205/BehaviorGaurd-AI/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

<p align="center"><img src="docs/images/ui/dashboard.png" alt="BehaviorGuard-AI organization dashboard (synthetic demo data)" width="900"></p>

BehaviorGuard-AI began as a B.Tech research project (January–June 2026) that led to a published paper. It is a full-stack system: a FastAPI backend, PostgreSQL storage, an ML pipeline, an LLM email-audit stage and a React analyst dashboard. In November and December 2026 we tested it against the **official ground truth of the CERT Insider Threat dataset**. That test showed which parts of the original design work, which do not, and which numbers in the paper need correcting. We then rebuilt the model with a proper train / validation / sealed-test split.

| | Original model (V6, causal) | Improved model (E9) |
|---|---|---|
| ROC-AUC on held-out insiders | 0.83 (0.80–0.86) | **0.93 (0.91–0.95)** |
| Malicious windows caught at a 5% alert budget | 20% | **62% (50–74%)** |
| Malicious user-days caught at ~57 alerts/day per 1,000 users | 29% | **88% (80–94%)** |
| Insiders caught at that budget | 39 / 49 | **49 / 49** |
| Live scoring | batch only | **hourly streaming**, 45 ms per hourly batch, same recall as batch |

<sub>Sealed test: the held-out half of CERT r5.2 (1,000 users, 50 insiders), never used for any modeling choice. 95% confidence intervals come from resampling users. Details are in [docs/EVALUATION.md](docs/EVALUATION.md).</sub>

---

## Contents
1. [Problem and research questions](#1-problem-and-research-questions)
2. [Results](#2-results)
3. [System architecture](#3-system-architecture)
4. [Engineering journey](#4-engineering-journey)
5. [Corrections to the published paper](#5-corrections-to-the-published-paper)
6. [The analyst dashboard](#6-the-analyst-dashboard)
7. [Run it](#7-run-it)
8. [Repository map, data, citation and team](#8-repository-map-data-citation-and-team)

---

## 1. Problem and research questions

Insiders already have legitimate access, so signature-based defenses rarely see them. UEBA systems instead learn each person's normal behavior and surface deviations. Labeled insider incidents are rare and sensitive, so such systems are mostly unsupervised and hard to evaluate honestly. This project asks:

- **RQ1.** Does context (work shift, role, each person's own history) make unsupervised detectors better at finding real insiders?
- **RQ2.** Which detector carries the signal: density clustering (HDBSCAN), Isolation Forest, or per-peer-group models? Does combining them help?
- **RQ3.** What does a realistic analyst workload look like? How many real insider days are caught for a fixed number of alerts per day?
- **RQ4.** Can the pipeline run on **live** event streams, not only weekly batches, without losing accuracy?
- **RQ5.** Can an LLM, grounded in the written security policy, add useful context for flagged users? How robust is it?

## 2. Results

<p align="center">
<img src="docs/images/charts/fig_userday_budget.png" alt="Malicious user-days caught vs alerts per day" width="780"><br>
<img src="docs/images/charts/fig_recall_at_5pct.png" alt="Recall at 5% alert budget by model" width="780">
</p>

**Answers in short** (full tables in [docs/ML_PROGRESS.md](docs/ML_PROGRESS.md)):

- **RQ1. Yes, with features computed only from past data.** Personal-baseline features computed only from past data, plus 8 new ones (new or someone else's PC, how rare this hour or weekend is for this person, USB rarity and bursts), raised Isolation Forest AUC from 0.73 to 0.86 on the sealed test. Peer-group models built per shift (V3) were the best single detector in every release.
- **RQ2. HDBSCAN is the weakest detector on real insiders.** It scored AUC 0.54 on r6.2, 0.78 pooled over 174 insiders, and about chance when fitted once and applied to new data. The Isolation Forest and V3 carry the signal. A small gradient-boosting combiner trained on a *different* CERT release lifted held-out recall from 0.42 to 0.62. Taking the maximum with the unsupervised score keeps attack types the combiner never saw (scenario 4: 80%).
- **RQ3. One alert per user-day halves the workload.** About 57 alerts per day per 1,000 users cover 88% of malicious days. Precision is still under 1%, so alerts need triage. This is stated plainly, not hidden.
- **RQ4. Yes.** We fit HDBSCAN once offline and apply it with `approximate_predict`, which removes the batch-only constraint. A replay of 2.6 M events gave 99.3% of window scores identical to batch and the same recall. Costs: 7.4 µs per event, 45 ms per hourly batch, and about 1,760 windows/s on one core.
- **RQ5. Partly.** The heuristic pre-filter found every relevant email. But the LLM flagged 70% of benign batches and was misled by 6 of 10 prompt-injection emails, so this stage still needs hardening.

<p align="center">
<img src="docs/images/charts/fig_scenario_recall.png" alt="Recall by CERT insider scenario" width="780">
</p>

## 3. System architecture

```mermaid
flowchart LR
    subgraph Ingest
      A[Raw logon + USB events<br/>or weekly CSV upload] --> B[Per-user state<br/>past events only]
    end
    B --> C[User-hour window<br/>18 causal features]
    C --> D1[Isolation Forest]
    C --> D2[V3: KMeans peer groups<br/>per shift + IF per group]
    C --> D3[HDBSCAN per shift x role<br/>fitted offline, approximate_predict]
    D1 & D2 & D3 --> E[GBM combiner<br/>+ unsupervised IF/V3 hybrid]
    E --> F[Window score = max of the two ranks]
    F --> G[One alert per user-day<br/>at a fixed budget]
    G --> H[(PostgreSQL<br/>risk scores, alerts)]
    G --> I[Email stage: heuristic filter<br/>then policy-grounded LLM audit]
    H --> J[React analyst dashboard]
    I --> J
```

- **Backend:** FastAPI with stateful DB sessions, background pipeline jobs, single-query dashboard endpoints and live `/stream/*` endpoints.
- **Two model modes behind one switch:** `BEHAVIORGUARD_MODEL=v6` (default, the published pipeline with causal features) or `e9` (the improved model with live scoring).
- **Data:** PostgreSQL 15 with six schemas (core, events, features, ml, security, audit), migrations M1–M8.
- **Deep dive:** [backend_technical_report.md](backend_technical_report.md) (also as LaTeX/PDF).

## 4. Engineering journey

| When | Milestone |
|---|---|
| Jan–Feb 2026 | **V0–V2.** Contextual user profiling, per-user logon baselines, first Isolation Forest |
| Feb–Mar 2026 | **V3–V6.** Shift-wise peer groups (K-Means + IF), validation and explainability studies, feature expansion, then HDBSCAN per shift × role + IF (the paper model) |
| Mar–Jun 2026 | **Product.** FastAPI backend, PostgreSQL schema (8 migrations), React dashboard, RAG email-audit pipeline, Docker, hosted demo |
| 2026 | **Paper** published: *BehaviorGuard-AI: A Context Aware UEBA Framework for Insider Threat Detection Using Unsupervised Behavioral Analytics* |
| Nov 30, 2026 | **E0–E7.** Reproduction and audit: app/paper feature skew, label bug, HDBSCAN batch dependence, email-stage robustness |
| Dec 19, 2026 | **E8 + causal fix.** 174 real insiders across three releases; app features made causal; IF retrained |
| Dec 20, 2026 | **E9–E9c.** Proper split, USB + 8 features, learned combiner, user-day alerts, streaming; integrated into the app behind a switch |

The full story is in [docs/ENGINEERING_JOURNEY.md](docs/ENGINEERING_JOURNEY.md): each step, what broke, how we found it and what changed.

## 5. Corrections to the published paper

Reviewers who dig into this work should find these corrections here first:

1. **The synthetic-injection labels used for validation were broken.** An index collision in the V4 injection script moved the `is_injected` tags onto other rows, so detection rates measured on them carry no information. All results above use the official CERT answers instead.
2. **"2,763 behavioral clusters"** is the count for the largest shift × role context. The total over all 27 contexts is about 23,700.
3. **"11.80% of observations anomalous"** is a flag rate, not detection coverage. On ground truth, the OR hybrid doubled alerts with no gain in recall on r6.2.
4. **The research V5/V6 features used whole-period per-user statistics,** so they look ahead in time. Only the causal versions (app since Dec 19, E9) are deployable.
5. **HDBSCAN, the paper's primary detector, was the weakest on real insiders.** E9 keeps it as one input and fits it once, offline.

None of this changes the system design. It changes which component does the work and how results should be reported. Details: [docs/EVALUATION.md § Threats to validity](docs/EVALUATION.md#6-threats-to-validity-and-disclosures).

## 6. The analyst dashboard

All screenshots use the seeded **synthetic** demo organization (60 fictional employees). They contain no real people or data.

| Sign-in | Alerts and case triage |
|---|---|
| <img src="docs/images/ui/signin.png" width="430"> | <img src="docs/images/ui/alerts.png" width="430"> |
| **User investigation** | **Pipeline upload** |
| <img src="docs/images/ui/user_detail.png" width="430"> | <img src="docs/images/ui/upload.png" width="430"> |

Full-page captures: [dashboard](docs/images/ui/dashboard_full.png) · [alerts](docs/images/ui/alerts_full.png) · [user investigation](docs/images/ui/user_detail_full.png)

## 7. Run it

```bash
cp .env.example .env    # set DB_PASSWORD (any local value); OPENAI_API_KEY is optional (email stage)
docker compose up --build
# dashboard http://localhost:3000   ·   API docs http://localhost:8000/docs   ·   demo login: analyst / Admin@123
```

- **Use the improved model:** add `- BEHAVIORGUARD_MODEL=e9` to the backend environment, then upload `data/demo_raw_events.csv`, or replay it live with `tools/stream_smoke_test.py`.
- **Reproduce the evaluation:** see [docs/EVALUATION.md](docs/EVALUATION.md#7-reproducing-the-results) and `eval/docs/01_TESTING_PIPELINE.md`. The CERT data must be downloaded separately; see below.

## 8. Repository map, data, citation and team

- **Repository map:** [docs/REPO_STRUCTURE.md](docs/REPO_STRUCTURE.md)
- **Data:** CERT Insider Threat Test Dataset, releases r4.2, r5.2 and r6.2, with the official answer key. Lindauer, B. (2020), Carnegie Mellon University, [doi:10.1184/R1/12841247.v1](https://doi.org/10.1184/R1/12841247.v1), licensed CC BY 4.0. The data is **synthetic**, generated by the CERT Division with ExactData under DARPA sponsorship. It is not redistributed here. Download it from KiltHub.
- **Citation:** see [CITATION.cff](CITATION.cff).
- **Team:** Vinjamuri Bhuvanesh, Gennepally Sreehitha, Mohammed Abrar Hamed Khan. Faculty mentor: Dr. Namitha Parati, Department of CSE (Data Science), MVSR Engineering College, Hyderabad.
- **Contributing:** [CONTRIBUTING.md](CONTRIBUTING.md)
- **License:** code is released under the [MIT License](LICENSE). The CERT dataset keeps its own CC BY 4.0 license.

### Limitations

Results come from one synthetic benchmark with scripted insiders. They are not proof of performance on a real organization. Alert precision is under 1%. Only logon and USB activity are model inputs. The combiner learned from three attack scenarios. Live state runs in a single process. The email LLM stage is vulnerable to prompt injection. Each of these is discussed in [docs/EVALUATION.md](docs/EVALUATION.md).
