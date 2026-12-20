# ML model evaluation design

## Why we need a controlled benchmark

The repository has useful baselines, but they combine different settings and data: the V6 notebook scores the same population used to fit HDBSCAN; the CERT report has only 18 malicious logon windows; synthetic injections are controlled but partly hand-designed; . We must not pool these as though they were one independent real-world test.

The goal is to test the deployed path on chronologically held-out records, test detector components separately, and report the end-to-end cascade. Keep data, labels, and model versions frozen for each run.

## Fresh baseline reproduction (2026-12-19)

I reran `eval/scripts/e0_1_reproduce_v6.py` on the local `eval/staging/v6_compact.csv.gz` table with the saved V6 settings (3,366,264 windows; 27 shift × role contexts; 50/10 HDBSCAN; global IF contamination 0.06). A process-local compatibility shim bridged the installed `hdbscan` package's `ensure_all_finite` argument to the installed scikit-learn API; no project source was changed for the run. Output is saved as `eval/results/current_v6_reproduction_summary.json` and `current_v6_reproduction_per_context.csv`.

| Reproduction check | Result |
|---|---:|
| HDBSCAN primary flag rate | 6.3476% |
| IF diagnostic flag rate | 5.9999% |
| HDBSCAN flag agreement with saved V6 labels | 99.8481% |
| IF flag agreement with saved V6 flags | 100.0000% |
| IF score maximum absolute difference | 9.99e-17 |
| Contexts / sum of clusters across contexts | 27 / 23,718 |

This establishes that the research implementation and saved outputs are reproducible in this checkout. It is an in-sample parity test, not an accuracy evaluation. HDBSCAN cluster IDs themselves are arbitrary; their exact equality is not a meaningful model metric.

## What the ML model actually sees

At runtime, raw log records are aggregated into user-hour windows. The model gets these ten numeric/binary features, not the original event text or full event sequence:

| Feature | Runtime definition | Important characteristic / risk to test |
|---|---|---|
| `z_logon` | Current logon count minus prior-20-window mean, divided by prior sample standard deviation | Cold-starts and constant histories yield zero; extreme outliers are possible. |
| `z_pcs` | Same calculation for unique-PC count | Redundant with the next device features; unseen PCs themselves are not represented. |
| `logon_deviation` | Logon count minus prior-20-window mean | Overlaps with `z_logon` and `burst_score`. |
| `device_deviation` | Unique PCs minus prior-20-window mean | Overlaps with `z_pcs` and `device_ratio`. |
| `device_ratio` | Unique PCs / (prior mean PCs + 1) | Ratio shrinks values and becomes insensitive when baselines are large. |
| `burst_score` | Logons / (prior mean logons + 1) | Overlaps with `z_logon` and `logon_deviation`. |
| `hour_deviation` | Absolute difference between current hour and prior mean hour | Linear hour arithmetic mishandles midnight wrap (23:00 vs 01:00); test circular alternatives. |
| `session_gap` | Hours since previous active user window | Right-skewed, often zero at cold start; conflates normal schedule gaps with suspicious gaps. |
| `logon_logoff_ratio` | Logons / (logoffs + 1) | Can reflect missing logoffs or ingestion quality, not only behavior. |
| `night_activity_flag` | 1 for hours 22:00–06:00 | Coarse binary signal; does not encode role, timezone, holidays, or shift schedule. |

The feature set contains three overlapping logon-count signals and three overlapping device-count signals. The V6 HDBSCAN path robust-scales these ten features per shift × role group and marks density noise as risk. The app currently refits this clustering per uploaded batch using dynamic group sizes; the notebook used large groups and fixed parameters. The Isolation Forest artifact is trained on all available windows without threat labels, uses StandardScaler, and `contamination=0.06`; it is a separate diagnostic, not the current primary HDBSCAN flag. Its contamination gives a nominal training-set cutoff, not a measured false-positive rate.

Existing exploratory feature evidence supports testing this redundancy directly: the recorded synthetic ablation gave IF on `z_logon + z_pcs` PR-AUC 0.227 versus 0.155 for all ten features, although its ROC-AUC was lower (0.895 vs 0.961). The saved IF permutation analysis ranked `logon_deviation`, `burst_score`, and `logon_logoff_ratio` highest, while the separate random-forest explainer ranked other features highly (rank correlation −0.52). These are hypotheses from earlier benchmark runs, not confirmed feature importance on a held-out real-label set.

## Data available in this checkout

| Data | Present | Best use | Limit |
|---|---|---|---|
| CERT r6.2 raw `logon.csv`, `users.csv` | Yes, under `data/raw/` | Rebuild hourly feature inputs and fit unsupervised baselines | CERT is synthetic. |
| CERT r4.2 / r5.2 raw logon + role data | Yes, under `eval/data_labels/` | Broader labeled comparison across 170 additional insiders | E8 scores are full-release fits, not held-out predictions. |
| Processed V5/V6 datasets and labels | Yes, under `data/processed/` and `eval/staging/` | Reproduce notebook outputs and synthetic injection benchmarks | V6 includes the old injected rows; preserve clean/injected distinctions. |
| CERT answer archive | Yes, `eval/data_labels/cert_answers/answers.tar.bz2` | Ground-truth events for r4.2, r5.2, and r6.2 | Present; checksum/source details are in `eval/data_labels/MANIFEST.md`. |
| Login demo CSVs, June 13/20 | Yes, under `data/` | Pipeline smoke tests | Only 60 users; seeded and not representative test data. |

The official CERT Insider Threat Test Dataset is designed to provide background activity and malicious-actor scenarios. Use the KiltHub/SEI source and its answer archive, and record its license and release in the experiment manifest. CERT is an appropriate labeled research benchmark, but it is synthetic and should not be described as production real-world telemetry. See the [CMU SEI dataset page](https://www.sei.cmu.edu/insider-threat/) and [official SEI dataset record](https://resources.sei.cmu.edu/library/asset-view.cfm?assetid=508099).

## Recommended data portfolio

1. **Primary benchmark: pooled CERT r4.2/r5.2/r6.2.** These labels and raw logon sets are now present. Use them to reproduce E8 and characterize behavior over 174 insiders, while reporting each release separately.
2. **Held-out evaluation: split users/scenarios and time before fitting.** E8 is not held out: it fits unsupervised models and full-period features separately on each entire release. Do not describe its pooled results as cross-release generalization or final test performance.
3. **Controlled, raw-event synthetic benchmark.** Start from clean CERT background users and inject behavior into raw events *before* aggregation and feature extraction. Preserve untouched paired originals and attach labels to the injected intervals. Include burst logons, off-hours activity, new-device use, repeated exfiltration, slow drift, and coordinated multi-signal scenarios. Include benign confounders such as shift changes, travel, holidays, device replacement, missing events, and delayed ingestion. Use multiple generation seeds and keep one family/seed wholly held out.
4. **Optional real-world validation.** Seek a privacy-reviewed, de-identified organization log sample with incident labels and a benign operating period. Public CERT data and generated data alone cannot establish real-world performance.

Do not redistribute restricted source data. Store raw files outside the repository, keep an access note, file checksums, release/version, collection date, license, and preprocessing version in each run manifest. The synthetic CERT data is still sensitive to licensing and attribution terms.

## Split and run protocol

### Behavior detector

- Make an as-of-time split: early period for unsupervised fit, later period for validation, final latest period for one frozen test. Keep users/scenarios grouped where feasible; also report a time-only split to reflect deployment on known staff.
- Fit all scalers, profile baselines, and IF models on training only. Compute each row's features using only prior observations. Apply exactly the same pipeline to clean and injected records.
- For HDBSCAN, define and freeze its batch/context construction before test. Evaluate both full-population research batches and realistic upload sizes separately. Include stable fixed-parameter baseline and proposed settings; record context sizes and skipped groups.
- Select operating thresholds on validation using analyst capacity constraints (for example top 0.5%, 1%, 2%, and 5% of windows). Never choose thresholds from test labels. Keep the notebook's fixed `risk_score > 0.6` as the baseline, not as an assumed 1% budget.
- Report per-window and per-user-day precision, recall, FPR, PR-AUC, ROC-AUC, calibration/flag rate, recall@fixed alert budget, false alerts per 1,000 user-days, and workload per analyst. Show confusion matrix and absolute positive/negative counts. Bootstrap by user or scenario, not independent rows.
- Compare HDBSCAN, IF, their intersection, rank fusion, simple feature rules, and a non-model baseline under identical splits and alert budgets. Do not declare a “best” detector from flag rates alone.
- Add feature ablations and permutation tests on validation; run them on the frozen test only after selecting the hypothesis. Plot score distributions and alert rates by role/shift, period, and context size. Review feature correlations, missingness, cold-start behavior, and drift.


## Immediate ML evaluation milestones

1. Verify the answer archive against its publisher checksum and regenerate E8 labels from source events.
2. Create a clean, chronological and scenario-aware training/validation/test manifest.
3. Run V6 HDBSCAN, IF, and baselines on identical held-out partitions, including batch-size stability and the app's actual batch construction.
4. Select any feature, parameter, or threshold changes using validation data only; freeze the full input/scaling/model contract before evaluating the test split once.
5. Save row-level scores/labels, aggregate metrics, confidence intervals, feature diagnostics, environment versions, and dataset hashes for the paper.
