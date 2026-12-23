# BehaviorGuard-AI

BehaviorGuard-AI looks for insider threats by learning how each employee normally works and pointing out the days that don't fit. It reads logon, USB, file, email and web activity, scores every person once a day, and shows the results on a dashboard. For the people it flags, an LLM checks their emails against the company's security policy.

![Python](https://img.shields.io/badge/Python-3.10-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![scikit-learn](https://img.shields.io/badge/scikit--learn-1.3.2-F7931E?logo=scikitlearn&logoColor=white)
![React](https://img.shields.io/badge/React-dashboard-61DAFB?logo=react&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-compose-2496ED?logo=docker&logoColor=white)
[![CI](https://github.com/Bhuvan1205/BehaviorGaurd-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/Bhuvan1205/BehaviorGaurd-AI/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

<p align="center"><img src="docs/images/ui/dashboard.png" alt="BehaviorGuard-AI dashboard with demo data" width="900"></p>

We started this as our B.Tech project in January 2026 and [published a paper](BehaviorGuard-Paper1.pdf) on the first version. Later we ran it against real answer keys, found that parts of it didn't work as well as we thought, and rebuilt the detection model.

## Run it

```bash
cp .env.example .env    # set DB_PASSWORD to anything; OPENAI_API_KEY is only for the email check
docker compose up --build
```

- Dashboard: http://localhost:3000 (demo login: `analyst` / `Admin@123`)
- API docs: http://localhost:8000/docs

It starts with a made-up company of 60 employees. To see the full model work, upload `data/demo_raw_events.csv` on the Upload page, or stream it with `python tools/stream_smoke_test.py`. This needs a 99 MB model file that is too big for git; [DEPLOYMENT.md](DEPLOYMENT.md) explains where it goes, along with the settings and file format.

## How it works

```mermaid
flowchart LR
    A[Events: logon, USB,<br/>file, email, web] --> B[Each person's history]
    B --> C[Hourly logon and USB scores]
    B --> D[Daily file, email<br/>and web features]
    C & D --> E[Daily score per person]
    E --> F[Alerts]
    F --> G[Email check<br/>against the policy]
    F & G --> H[Dashboard]
```

1. **Learn what's normal.** The app keeps a running history for each person: usual hours, usual PCs, how often they use USB drives, which sites they visit. Scores only use what happened up to that day.
2. **Score each hour.** Isolation Forest, peer-group models and HDBSCAN score logon and USB activity.
3. **Score each day.** When the day ends, a gradient-boosted model combines those scores with file, email and web activity. Unusual logon or USB behavior can also raise an alert by itself, even if the model has never seen that kind of attack.
4. **Alert.** You choose roughly how many alerts you can handle per day, and only the highest scores get through. Each alert lists what stood out, such as "Copied 18 files to a USB drive".
5. **Check emails.** For the most anomalous people, the emails they sent around that time go through a filter and then to an LLM along with the security policy.

The detection model never reads message text, page contents or files. Only the email check does.

The backend is FastAPI with PostgreSQL, and the frontend is React. There's a longer write-up in [backend_technical_report.md](backend_technical_report.md). The two older models are still there: set `BEHAVIORGUARD_MODEL` to `e9` for hourly alerts, or `v6` for the version in the paper.

## How well it works

We tested on the [CERT insider threat dataset](https://doi.org/10.1184/R1/12841247.v1), which simulates companies with a few employees who steal data or sabotage systems. We trained on one company and tested on 1,000 people from another, allowing 5 alerts a day:

| | Paper version (V6) | Second version (E9) | Current (E10) |
|---|---|---|---|
| Malicious days caught | 1% | 16% | **68%** |
| Insiders caught at least once | 3 of 51 | 37 of 51 | **44 of 51** |
| Alerts that were false | 99.8% | 96.0% | **83.0%** |

<p align="center"><img src="docs/images/charts/fig_e10_workload.png" alt="Malicious days caught and share of real alerts, by alerts per day" width="880"></p>

The biggest jump came from adding web activity. In this data, people often browse job sites before they copy files to a USB drive, and logon data alone can't see that.

<p align="center"><img src="docs/images/charts/fig_e10_data_sources.png" alt="Malicious days caught as each data source is added" width="820"></p>

### What it's still bad at

- **Most alerts are false.** The test company also has far more insiders than a real one would. On three other companies with 12 insiders among 7,000 people, it caught all 12, but more than 99% of alerts were false.
- **New kinds of attack.** One attack type wasn't in the training data, and it caught only 26% of those days at 10 alerts a day.
- **It has only seen simulated data.** Real logs are messier, so expect worse results.
- **Alerts come at the end of the day**, not while something is happening.
- **The app's numbers differ a little from the table.** It has to pick its alert cutoff in advance, so on the same test it raised 6.6 alerts a day, caught 71% of malicious days, and 86.5% of alerts were false.
- **The email check is lightly tested.** The current version gave the expected answer on 78 of 80 test cases, but those emails and their labels were AI-generated.

More numbers: [E10 results](eval/RESULTS_E10.md), [all model versions](docs/ML_PROGRESS.md), [how we tested](docs/EVALUATION.md), [email check](eval/ragas/RESULTS_RAGAS.md).

## What we got wrong in the paper

- **Our validation labels were broken.** A bug in the script that injected fake attacks put the labels on the wrong rows, so the detection rates based on them mean nothing. Everything above uses CERT's own answer key.
- **HDBSCAN was supposed to be the main detector, and it turned out to be the weakest.** Isolation Forest and the peer-group models do most of the work on logon data.
- **"2,763 clusters" was only the largest group.** Across all 27 groups there are about 23,700.
- **"11.80% anomalous" is how much we flagged,** not how much we caught.
- **Some features used future data.** They averaged over a person's whole history, including days after the one being scored. The app no longer does this.

The story of how we found these is in [docs/ENGINEERING_JOURNEY.md](docs/ENGINEERING_JOURNEY.md).

## Screenshots

Everything here is demo data.

| Alerts | One person's history |
|---|---|
| <img src="docs/images/ui/alerts.png" width="430"> | <img src="docs/images/ui/user_detail.png" width="430"> |
| **Upload** | **Sign-in** |
| <img src="docs/images/ui/upload.png" width="430"> | <img src="docs/images/ui/signin.png" width="430"> |

## Finding your way around

| Folder | What's in it |
|---|---|
| `app/` | Backend and detection code |
| `frontend/` | Dashboard |
| `Database/` | SQL migrations |
| `notebooks/` | The original models, V0 to V6 |
| `eval/` | Test scripts and results |
| `docs/` | Longer write-ups |

There's a fuller map in [docs/REPO_STRUCTURE.md](docs/REPO_STRUCTURE.md). To rerun the tests, follow [docs/EVALUATION.md](docs/EVALUATION.md#7-reproducing-the-results). You'll need to download the CERT data yourself.

## Team

Vinjamuri Bhuvanesh, Gennepally Sreehitha and Mohammed Abrar Hamed Khan, with Dr. Namitha Parati as our mentor, at MVSR Engineering College, Hyderabad.

If you use this work, see [CITATION.cff](CITATION.cff). Contributions are welcome; [CONTRIBUTING.md](CONTRIBUTING.md) covers setup. The code is under the [MIT License](LICENSE). The CERT dataset (Lindauer, 2020, Carnegie Mellon University) is under CC BY 4.0 and isn't included here.
