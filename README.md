# BehaviorGuard-AI

**Context-aware insider-threat detection (UEBA): behavioral anomaly detection on logon, USB, file, email and web activity, plus policy-grounded LLM review of the emails of high-risk users.**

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

**Latest result (December 22, 2026).** On 1,000 held-out users from a company the model was not trained on, at the same workload of 5 alerts a day per 1,000 users:

| | Original (V6) | Previous (E9) | **New (E10)** |
|---|---|---|---|
| Malicious user-days caught | 1% | 16% | **68% (55–78%)** |
| Alerts that are real (precision) | 0.2% | 4.0% | **17% (11–24%)** |
| Insider cases caught | 3/51 | 37/51 | **44/51** |
| ROC-AUC (user-days) | 0.88 | 0.91 | **0.98** |

<sub>Brackets are 95% confidence intervals from resampling users. All data is synthetic (CERT), and about 5% of these users are insiders; where insiders are rarer, far fewer alerts are real (see [How to read these numbers](#how-to-read-these-numbers)). E9 and V6 cannot see web-only or email-only days; on days with logon or USB activity, E10 catches 50% and E9 30%. E10 made no choice on these users, but E9 had already been scored on them, so this is a held-out test, not a blind one. The app scores raw event data with E10 by default. Details: [eval/RESULTS_E10.md](eval/RESULTS_E10.md).</sub>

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

### More threats caught for the same workload

<p align="center"><img src="docs/images/charts/fig_e10_workload.png" alt="Malicious days caught and share of real alerts against alerts per day, for E10, E9 and V6" width="880"></p>

An alert is one flagged user on one day. Every model gets the same number of alerts, so the comparison is fair on analyst time.

| Alerts per day per 1,000 users | Malicious days caught: E10 (95% CI) | E9 | V6 | Alerts that are real: E10 (95% CI) | E9 | V6 | Insider cases caught: E10 | E9 | V6 |
|---|---|---|---|---|---|---|---|---|---|
| 2 | **55% (44–65%)** | 10% | 0% | **34.8% (24.3–45.6%)** | 6.6% | 0.2% | **43/51** | 31/51 | 1/51 |
| 5 | **68% (55–78%)** | 16% | 1% | **17.0% (11.0–24.1%)** | 4.0% | 0.2% | **44/51** | 37/51 | 3/51 |
| 10 | **76% (65–85%)** | 19% | 4% | **9.5% (6.1–13.6%)** | 2.4% | 0.5% | **48/51** | 39/51 | 15/51 |
| 20 | **82% (73–89%)** | 25% | 9% | **5.1% (3.3–7.3%)** | 1.6% | 0.6% | **49/51** | 42/51 | 31/51 |
| 50 | **93% (89–97%)** | 50% | 34% | **2.3% (1.6–3.2%)** | 1.3% | 0.9% | **51/51** | 51/51 | 37/51 |

### What each kind of data adds

<p align="center"><img src="docs/images/charts/fig_e10_data_sources.png" alt="Recall as data sources are added one at a time" width="820"></p>

E9 used only logon and USB logs. E10 adds file copies, email metadata and web browsing, and ranks whole user-days. Web browsing helps most, because job hunting on sites new to that person comes before most USB theft in this dataset. Peer-group and event-sequence features added almost nothing once web data was in.

### Which attacks are caught

<p align="center"><img src="docs/images/charts/fig_e10_scenarios.png" alt="Recall by attack scenario for E10, E9 and V6" width="820"></p>

USB data theft (scenario 2) was the biggest blind spot and is now mostly caught (91%, up from 8%). Scenario 4 remains weak (26%) because the training company has no example of it.

### Does it hold up elsewhere?

<p align="center"><img src="docs/images/charts/fig_e10_three_tests.png" alt="Recall at 10 alerts a day in three separate tests" width="820"></p>

| Test | What it checks | Insider cases | Days caught at 10 alerts/day: E10 | E9 | Alerts that are real: E10 | E9 |
|---|---|---|---|---|---|---|
| **A. New company, held-out users** | Train on r4.2, test on half of r5.2's users | 51 | **76% (65–85%)** | 19% (13–26%) | **9.5%** | 2.4% |
| **B. Releases not used to build E9 or E10** | Train on r4.2 + r5.2, test on r4.1, r5.1 and r6.2 | 12 | **78%** | 20% | **0.4%** | 0.1% |
| **C. Known company, new users** | 5-fold cross-validation by user over r4.2 + r5.2 | 169 | **96% (94–98%)** | 30% (26–34%) | **14.4%** | 4.5% |

Test A is the one to quote for a new organization. Test B is the only one on companies this model had never touched. It catches 12 of 12 insiders, but with so few of them the percentages are rough. Test C is the most optimistic, because the model has seen other insiders from the same companies.

### How to read these numbers

- **The data is synthetic.** Insiders follow scripts, and some traces are cleaner than real life. For example, normal CERT users never send mail from a colleague's PC, but scenario 4 insiders do. Real-world results would likely be lower.
- **Precision is still limited.** At 5 alerts a day per 1,000 users, about 1 alert in 6 is real, compared with 1 in 25 for E9. That test company also has an unusually high share of insiders, about 5% of users. In test B, where fewer than 1 user in 500 is an insider, only 0.4% of alerts are real at 10 a day. Expect the lower figure in practice.
- **The label is wider than before.** These tables count every malicious day, including days with only web or email activity, which E9 cannot see. Counting only days with logon or USB activity, E10 catches 50% and E9 30% at 5 alerts a day.

### Exact false alarms

On the same held-out test (345,856 user-days, 649 of them malicious). "False-alarm share" is the part of all alerts that turn out to be normal days.

| Alerts per day per 1,000 users | Alerts raised | Real | False | **False-alarm share, E10** | E9 | Normal user-days wrongly flagged, E10 |
|---|---|---|---|---|---|---|
| 1 | 517 | 249 | 268 | **51.84%** | 88.78% | 0.08% |
| 2 | 1,034 | 360 | 674 | **65.18%** | 93.42% | 0.20% |
| 5 | 2,585 | 440 | 2,145 | **82.98%** | 95.98% | 0.62% |
| 10 | 5,170 | 491 | 4,679 | **90.50%** | 97.58% | 1.36% |
| 20 | 10,340 | 531 | 9,809 | **94.86%** | 98.40% | 2.84% |
| 50 | 25,850 | 605 | 25,245 | **97.66%** | 98.74% | 7.31% |

Where insiders are rare the share is higher: in test B (12 insiders among 7,000 users), 99.31% of E10's alerts are false at 5 a day, against 99.86% for E9.

### The version that runs in the app

The table above fills each budget exactly, which needs the whole test period. The app cannot do that: it uses an alert line fixed in advance. At its default setting (5 a day per 1,000 users) it raised 6.6 alerts a day on the held-out users, caught **71% (59–81%)** of malicious days and 46 of 51 cases, and **86.5%** of its alerts were false. On test B it raised 3.0 a day, caught 66% of malicious days and 12 of 12 insiders, and 99.0% of its alerts were false.

### Answers to the research questions

- **RQ1. Context helps.** Features computed only from a person's past raised Isolation Forest AUC from 0.73 to 0.86 (E9). Per-shift peer-group models (V3) were the best single detector.
- **RQ2. HDBSCAN is the weakest detector on real insiders.** It scored AUC 0.54 on r6.2, 0.78 pooled over 174 insiders, and about chance when fitted once and applied to new data. The Isolation Forest and V3 carry the signal, and a ranker trained on another company's labeled incidents adds to them.
- **RQ3. Workload.** 5 alerts a day per 1,000 users cover 68% of malicious days and 44 of 51 insider cases. Catching 93% takes 50 alerts a day.
- **RQ4. Live scoring works for E9.** A replay of 2.6 M events gave 99.3% of window scores identical to batch and the same recall, at 45 ms per hourly batch. E10 scores each user once, when the day closes. Replaying 7.9 M raw events through the app code gave the same alert decision as the evaluation on 99.96% of 80,135 user-days.
- **RQ5. The LLM email stage is only partly reliable.** The heuristic pre-filter found every relevant email, but the LLM flagged 70% of benign batches and was misled by 6 of 10 prompt-injection emails.

Older results, including the E9 charts, are in [docs/ML_PROGRESS.md](docs/ML_PROGRESS.md).

## 3. System architecture

```mermaid
flowchart LR
    subgraph Ingest
      A[Raw events: logon, USB, file,<br/>email, web. Upload or live] --> B[Per-user state<br/>past events only]
    end
    B --> C[User-hour window<br/>18 causal features]
    C --> D1[Isolation Forest]
    C --> D2[V3: KMeans peer groups<br/>per shift + IF per group]
    C --> D3[HDBSCAN per shift x role<br/>fitted offline, approximate_predict]
    B --> C2[User-day: file, email, web,<br/>own baseline, peers, sequences]
    D1 & D2 & D3 --> C2
    C2 --> E[E10 daily ranker<br/>gradient-boosted trees]
    D1 & D2 --> U[E9 unsupervised score]
    E & U --> F[Day score = max of the two ranks]
    F --> G[One alert per user-day<br/>at a fixed budget]
    G --> H[(PostgreSQL<br/>risk scores, alerts)]
    G --> I[Email stage: heuristic filter<br/>then policy-grounded LLM audit]
    H --> J[React analyst dashboard]
    I --> J
```

The diagram shows the app's default model, E10 (`app/services/e10_scorer.py`). The E9 detectors score each user-hour first. When the day closes, E10 adds file, email and web features and ranks each user once. Only metadata is used, never message or page text.

- **Backend:** FastAPI with stateful DB sessions, background pipeline jobs, single-query dashboard endpoints and live `/stream/*` endpoints.
- **One switch for the model:** `BEHAVIORGUARD_MODEL=e10` (default, daily alerts), `e9` (hourly alerts from logon and USB only) or `v6` (the published pipeline). Files with pre-aggregated windows always use V6.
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
| Dec 22, 2026 | **E10.** File, email and web logs added; daily second-stage ranker; tested on held-out users, by cross-validation and on three more CERT releases; now the app's default model for raw events |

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

- **Try E10:** upload `data/demo_raw_events.csv` on the Upload page, or replay it live with `python tools/stream_smoke_test.py`. It needs the 99 MB E9 model file, which is not in git (see [DEPLOYMENT.md](DEPLOYMENT.md)). Settings and file columns are described there too.
- **Reproduce the evaluation:** see [docs/EVALUATION.md](docs/EVALUATION.md#7-reproducing-the-results) and `eval/docs/01_TESTING_PIPELINE.md`. The CERT data must be downloaded separately; see below.

## 8. Repository map, data, citation and team

- **Repository map:** [docs/REPO_STRUCTURE.md](docs/REPO_STRUCTURE.md)
- **Data:** CERT Insider Threat Test Dataset, releases r4.1, r4.2, r5.1, r5.2 and r6.2, with the official answer key. Lindauer, B. (2020), Carnegie Mellon University, [doi:10.1184/R1/12841247.v1](https://doi.org/10.1184/R1/12841247.v1), licensed CC BY 4.0. The data is **synthetic**, generated by the CERT Division with ExactData under DARPA sponsorship. It is not redistributed here. Download it from KiltHub.
- **Citation:** see [CITATION.cff](CITATION.cff).
- **Team:** Vinjamuri Bhuvanesh, Gennepally Sreehitha, Mohammed Abrar Hamed Khan. Faculty mentor: Dr. Namitha Parati, Department of CSE (Data Science), MVSR Engineering College, Hyderabad.
- **Contributing:** [CONTRIBUTING.md](CONTRIBUTING.md)
- **License:** code is released under the [MIT License](LICENSE). The CERT dataset keeps its own CC BY 4.0 license.

### Limitations

Results come from one synthetic benchmark with scripted insiders. They are not proof of performance on a real organization. Most alerts are still false. Attack types missing from the training data are caught much less often (scenario 4: 26% at 10 alerts a day). E10 raises its alerts at the end of the day, not within the hour. Live state runs in a single process. The email LLM stage is vulnerable to prompt injection. Each of these is discussed in [docs/EVALUATION.md](docs/EVALUATION.md).
