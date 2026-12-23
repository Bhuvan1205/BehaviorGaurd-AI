# BehaviorGuard-AI evaluation documentation (Dec 20, 2026)

Start here. These files summarize all testing from Nov 30 to Dec 20, 2026.

| File | What it covers |
|---|---|
| [01_TESTING_PIPELINE.md](01_TESTING_PIPELINE.md) | Datasets, labels, splits (with the sealed test), features, models, thresholds, baselines, metrics, how to rerun every script |
| [02_RESULTS_E0_to_E9c.md](02_RESULTS_E0_to_E9c.md) | Every experiment's key table in one place |
| [03_FINDINGS_AND_LIMITATIONS.md](03_FINDINGS_AND_LIMITATIONS.md) | What we learned, what must be disclosed, and what the results do not show |
| [04_FIXES_AND_IMPROVEMENTS.md](04_FIXES_AND_IMPROVEMENTS.md) | App fixes, improvements built in eval/, what was tried and dropped, next steps |
| [DATA_MANIFEST.md](DATA_MANIFEST.md) | Where the CERT data comes from, with checksums (the data is not in this repository) |

Summaries for readers new to the project: [`docs/EVALUATION.md`](../../docs/EVALUATION.md) and [`docs/ML_PROGRESS.md`](../../docs/ML_PROGRESS.md).

Detailed write-ups stay where they were: `eval/README.md` (E0), `eval/RESULTS.md` (E1–E7), `eval/RESULTS_E8.md`,
`eval/results/frozen_release/TEST_METRICS.md`, `eval/RESULTS_E9.md` (E9, E9b, E9c), `eval/models/e9_release/RELEASE_NOTES.md`.
Earlier planning notes in `eval/` (EVALUATION_DESIGN.md, ML_TEST_PLAN.md, HDBSCAN_VALIDATION.md, PIPELINE_CHECK.md) are dated Dec 19 and kept as written.

## Changes made to the original project (Dec 20, 2026)

1. `README.md` rewritten for the current system and evaluation.
2. Plain-text database credentials removed from `DEPLOYMENT.md` and code defaults; the hosted demo was retired.
3. The Dec 19 app fixes committed (causal features, HDBSCAN-only V6 flag, retrained causal IF).
4. E9 ported into the app behind `BEHAVIORGUARD_MODEL=e9`: raw logon/USB ingestion, 18 features, frozen-bundle scoring, user-day alerts and live `/stream/*` endpoints.
5. Paper corrections are listed in the root README ("What we got wrong in the paper") and `docs/EVALUATION.md` (§6).
