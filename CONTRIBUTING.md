# Contributing

Thanks for your interest. This is a research project, so changes that affect results need evidence.

## Setup
1. `cp .env.example .env` and set `DB_PASSWORD` (any local value). Never commit `.env` or real credentials.
2. `docker compose up --build`, or run the backend locally with Python 3.10 (`requirements.txt` + `requirements-inference.txt`) and the frontend with `cd frontend && npm ci && npm run dev`.
3. The demo login is `analyst` / `Admin@123` (a local demo account only).

## Ground rules
- **Keep the default path stable.** `BEHAVIORGUARD_MODEL=v6` must keep producing identical results. Put new model behavior behind a switch.
- **Use causal features only.** A feature may use only events that happened before the window it describes.
- **Respect the sealed test.** Make modeling choices on the validation half of r5.2. Do not tune on the sealed half. If a change needs a new test, say so and describe the extra look in the results.
- **Report the workload.** Alongside AUC, report recall at a fixed budget (alerts per day per 1,000 users) with confidence intervals.
- **Keep data out of git.** No raw CERT data, row-level score files or model binaries (`*.joblib`, `*.part*`). `eval/docs/DATA_MANIFEST.md` explains where the data comes from.

## Pull requests
- Describe what changed, why, and how you checked it (commands and numbers).
- Run the app once in each mode (`v6`, `e9`) and run `tools/stream_smoke_test.py` if you touched live scoring.
- Keep secrets out of code, commits and screenshots.
