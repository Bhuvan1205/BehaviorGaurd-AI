# 1. The testing pipeline, end to end

This is how BehaviorGuard-AI was tested between Nov 30 and Dec 20, 2026. All of it lives in `eval/`. The original project code,
the saved models in `notebooks/models/` and the frozen release in `eval/results/frozen_release/` were only read, never changed.

## 1.1 Datasets

| Data | What it is | Where | Used for |
|---|---|---|---|
| CERT r6.2 | 4,000 users, 17 months, 3.37 M user-hour logon windows, 5 insiders | `data/raw/logon.csv`, `eval/staging/` | The paper's own data. E0 to E7, frozen release training |
| CERT r4.2 | 1,000 users, 70 insiders (scenarios 1–3) | `eval/data_labels/cert_r4.2/` (logon, device, LDAP) | E8, frozen release test, **E9 training set** |
| CERT r5.2 | 2,000 users, 99 insiders (scenarios 1–4) | `eval/data_labels/cert_r5.2/` (logon in 3 parts, device, LDAP) | E8, frozen release test, **E9 validation and sealed test** |
| Answers | Official ground truth: every malicious event of every insider in every release | `eval/data_labels/cert_answers/answers.tar.bz2` | All labels |
| Demo data | The app's seeded June 2026 users and emails | `data/dataset*_2026-06-*.csv` | Demo end-to-end check |

Sources and checksums are in `eval/data_labels/MANIFEST.md`. The data came from CMU KiltHub (figshare article 12841247) and the
publisher's sha256 values match. The r6.2 device log is not in the project, so r6.2 cannot be used to train the USB features.

CERT is synthetic. The insiders were scripted into the data, so results describe behavior on CERT, not on a real company.

## 1.2 Labels

Labels come only from the answers file, matched to windows by user and hour. There are several levels, always reported separately:

| Level | Positive when | Used in |
|---|---|---|
| Logon window | the user-hour holds a malicious logon/logoff event | E1, E8, frozen release |
| Observable window | the user-hour holds a malicious logon **or USB** event | E9 (primary) |
| Any-activity window | the user-hour holds any malicious event (also email, web, file) | E8 (secondary) |
| User-day | the day holds a malicious event (observable, or any) | E1, E8, E9b |
| Insider | the user is one of the release's insiders | user-level checks |

The paper's own synthetic labels (`is_injected`, V4) are **not usable**. An index bug in the V4 injection script moved the tags onto
other rows (E2a). Every result here uses either the CERT answers or injections that we rebuilt and verified (E2b).

## 1.3 Splits

| Stage | Fit (no labels) | Choices made on | Test |
|---|---|---|---|
| E0–E7 | r6.2, as the paper did | — | r6.2 in-sample, so these are descriptive |
| E8 | each release on itself, unsupervised | — | same release (exploratory) |
| Frozen release | r6.2 | — | r4.2 and r5.2 (external release; previously explored in E8) |
| **E9** | **r4.2, all 1,000 users** (the GBM combiner also uses r4.2 labels) | **r5.2 validation half** (1,000 users, 49 insiders) | **r5.2 sealed half** (1,000 users, 50 insiders) |

The E9 split is by user, stratified by insider scenario, with seed 2026. It is saved in `eval/results/e9/e9_split_r52.csv`.
The sealed half was scored once, for E9, by `e9_final_test.py`, which refuses to run twice. It was then used once more each for
E9b (user-day grouping, chosen on validation) and for the E9c streaming parity check. The window model did not change after
the first look. Both extra uses are disclosed.

## 1.4 Windows and features

A window is one user-hour. Up to E8 the windows held logon activity only. From E9, an hour with only USB activity is also a window.
Without those hours, most USB data theft cannot be seen.

| Feature set | Features | Look-ahead? |
|---|---|---|
| Research V5/V6 (paper) | 10: z_logon, z_pcs, logon_deviation, device_deviation, device_ratio, burst_score, hour_deviation, session_gap, logon_logoff_ratio, night_activity_flag | **Yes**: per-user mean/std over the whole period |
| App, causal (fixed Dec 19) | the same 10, computed from the previous 20 windows only | No |
| E9 new (+8) | new_pc_logons, foreign_pc, hour_rarity, weekend_rarity, usb_connects, usb_rarity, usb_day_burst, usb_offhours | No: past events only |

What the new features measure:
- `new_pc_logons`: logons to a PC this user never used before, after a 14-day warm-up.
- `foreign_pc`: how much the PC belongs to someone else, from earlier logon shares, for PCs with at least 5 earlier logons.
- `hour_rarity` and `weekend_rarity`: how unusual this hour or weekend is for this user's own history.
- The four USB features: whether the user plugged in a USB device, how unusual that is for them, today's USB rate compared with their
  past daily rate, and USB use at unusual hours.

## 1.5 Models

| Detector | Recipe | Status in the E9 release |
|---|---|---|
| Isolation Forest (global) | 200 trees, StandardScaler | kept, 18 features |
| HDBSCAN per shift × role | min_cluster_size 50, min_samples 10, RobustScaler, risk = 0.6·noise + 0.4·(1 − probability) | kept, fitted once offline, applied with `approximate_predict` |
| V3 | per shift: KMeans(4) on user profiles, then an IF per cluster | kept, 5 V3 features + 8 new; profile from the user's first 60 days |
| GBM combiner (new) | HistGradientBoosting, depth 3, inputs = the three detector ranks + 18 features; trained on r4.2 labels, every insider given equal total weight | new |
| Final score | max(rank(GBM), rank(0.3·rank(IF) + 0.7·rank(V3))) | new; replaces the paper's OR flag |

Ranks are always relative to the training scores. A test batch therefore never changes another window's score.

## 1.6 Thresholds and budgets

No threshold is ever chosen from test labels.
- Frozen release: the IF's built-in contamination cut (0.06), fixed at training time.
- E1–E8, E9: fixed **alert budgets**, a share of windows (1, 2, 5, 10%). The threshold is the score quantile on unlabeled training data.
- E9b: **user-day budgets**, in alerts per day per 1,000 users (2, 5, 10, 20, 50, 100), set on r4.2 training user-days.

Comparing detectors at the same budget matters. A detector that flags more will always "catch" more.

## 1.7 Baselines (always on the same rows and labels)

Random scores, the night-hour rule (22:00–06:00), the max(z_logon, z_pcs) rule, the "new or someone else's PC" rule, the paper's
HDBSCAN and IF, the paper's OR flag, V3, and the frozen r6.2 release IF. E3 also tested ECOD, LOF and an autoencoder.

## 1.8 Metrics

- Ranking: ROC-AUC, and PR-AUC with the positive rate shown as its floor.
- At budget: recall, precision, flag rate, alerts per day per 1,000 users, and lift (precision ÷ base rate).
- Coverage: insiders with at least one alert on their malicious activity, malicious user-days caught, users ever alerted, and median days to first alert.
- Per scenario: recall for CERT scenarios 1–4.
- Uncertainty: 95% bootstrap intervals that **resample users**, not windows (300 resamples on test). Windows of one user are not independent.

## 1.9 How to rerun

Heavy steps ran in a 4-core, 15 GB Linux container. The device VM has 3 GB of RAM and no scikit-learn.

| Step | Command (from `eval/scripts/`) | Output |
|---|---|---|
| E0 reproduction and parity | `e0_1_reproduce_v6.py`, `e0_2_3_parity.py`, `e0_4_batch_stability.py` | `results/e0_*` |
| E1 r6.2 ground truth | `prep_data.py`, `e1_cert_ground_truth.py` | `results/e1_*` |
| E2 injections | `e2a_recovered_v4_labels.py`; `features_v5.py` + `e2b_rebuilt_injection.py` (seeds 1–3) | `results/e2a_*`, `results/e2b_*` |
| E3–E7 | `e3_ablations.py`, `e4a_stability.py`, `e5_workload.py`, `e6_explanations.py`, `e7a_email_heuristics.py`, `e7b_llm_verdicts.py` | `results/e3_*` … `e7_*` |
| Demo | `demo_e2e.py` | `results/demo_e2e_*` |
| E8 more insiders | `e8_more_insiders.py RELEASE DATA ANSWERS notebooks/v4_pipeline.py OUT`, then `e8_pooled.py` | `results/e8_*` |
| Frozen release test | `frozen_release_eval.py` (not ours; read-only) | `results/frozen_release/` |
| E9 features | `e9_prep.py 4.2 …` and `e9_prep.py 5.2 …` | work tables (parquet) |
| E9 frozen-model scores | `e9_frozen_scores.py` (needs scikit-learn 1.3.2) | adds `frozen_IF_r62` |
| E9 fit + validation | `e9_train_eval.py fit WORK`, `e9_cache_scores.py WORK train/val/test`, `e9_experiments.py WORK` | `results/e9/e9_val_experiments.csv` |
| E9 sealed test | `e9_final_test.py WORK` (refuses a second run) | `results/e9/e9_test_report.json`, `e9_summary.csv` |
| E9b user-day | `e9b_userday.py WORK val`, then `… test` | `results/e9/e9b_*` |
| E9c freeze + streaming | `e9c_freeze.py WORK OUT`, `e9c_stream.py REL WORK DATA LDAP test`, `e9c_parity.py REL WORK test` | `models/e9_release/`, `results/e9/e9c_*` |

Run times on 4 cores: E9 prep about 15 s (r4.2) and 30 s (r5.2); fitting all detectors about 7 minutes; the streaming replay of
2.6 M events about 12 minutes, mostly model calls.

Environments:
- E9: Python 3.13, scikit-learn 1.10.0, hdbscan 0.8.44.
- The app's old pickles need scikit-learn 1.3.2 (a separate virtual environment).
- E0–E8: scikit-learn 1.7.2.
