# BehaviorGuard-AI evaluation: week 1 (E0, reproduction and app parity)

**The full results for E1 to E7 and the demo check are in `RESULTS.md`.** This file covers E0 only.

Run 2026-11-30. Nothing outside this `eval/` folder was changed.
The full plan is in the project doc "BehaviorGuard-AI: Project Walkthrough and Evaluation Plan".

## Environment
Python 3.13.18, scikit-learn 1.7.2 (same version the saved models were pickled with), hdbscan 0.8.44,
numpy 2.2.6, pandas 2.3.3, scipy 1.18.1. Runs in a 4-core, 15 GB Linux container.
Input hashes: `results/e0_sha256_manifest.txt`.
Input data: `staging/v6_compact.csv.gz` is a column subset of
`data/processed/behavior_dataset_v6_clusters.csv` (same rows, same order), made with awk.

## Results

### E0.1 Reproducing V6 (`scripts/e0_1_reproduce_v6.py`)
| Metric | Paper / stored | Rerun, all rows | Rerun, injected rows removed |
| --- | --- | --- | --- |
| Rows | 3,366,264 | 3,366,264 | 3,349,377 |
| HDBSCAN noise rate | 6.35% | 6.33% | 6.41% |
| Isolation Forest rate | 6.00% | 6.00% | 6.00% |
| Union (paper Table 1) | 11.80% | 11.77% | 11.90% |
| Clusters as reported (distinct label values) | 2,763 | 2,760 | 2,753 |
| Clusters actually found (sum over 27 contexts) | 23,708 (stored labels) | 23,733 | 23,633 |

* Isolation Forest reproduces exactly (max score difference 2e-16, 100% flag agreement).
* HDBSCAN reproduces to 99.32% row-level flag agreement. Cluster ids differ (13% exact match),
  which is expected when a few clusters split differently.
* **The paper's 2,763 is not the number of clusters.** V6 labels each of the 27 contexts from 0,
  then counts distinct label values across all of them. 2,763 is the cluster count of the single
  largest context (night x industrial_engineering). The real total is about 23,700.
* Removing the 16,887 injected rows changes the headline rates by less than 0.1 percentage point.

### E0.2 Feature parity (`scripts/e0_2_3_parity.py`, 150 random users, 130,620 windows)
The app's `feature_engine.py` was run on each window with that user's previous 20 windows as history.
| Feature | Research mean | App mean | Rows identical | Spearman |
| --- | --- | --- | --- | --- |
| z_logon | 0.000 | 0.035 | 0% | 0.17 |
| z_pcs | 0.000 | 0.023 | 8% | 0.21 |
| logon_deviation | 0.000 | 0.036 | 0% | 0.14 |
| device_deviation | 0.000 | 0.023 | 54% | 0.19 |
| device_ratio | 0.503 | 0.011 | 0% | 0.19 |
| burst_score | 0.370 | 0.018 | 41% | 0.14 |
| hour_deviation | 4.23 | 2.47 | 0% | 0.94 |
| session_gap | 13.52 | 4.55 | 0% | -0.70 |
| logon_logoff_ratio | 0.569 | 0.588 | 100% | 0.99 |
| night_activity_flag | 0.035 | 0.038 | 100% | 0.96 |

Causes, from the code: the app clips deviations at zero and subtracts 0.5 from the ratios; it uses
the last 20 windows instead of the user's full history; it turns zero counts into 1 in the history;
hour deviation is circular and minus 2 hours; and session_gap means "typical gap minus current gap"
in the app but "hours since the previous window" in research (hence the negative correlation).

### E0.3 Score parity (same sample)
| Path | Spearman vs stored score | Flag rate | Flag agreement with stored |
| --- | --- | --- | --- |
| Saved scaler + saved IF on research features | 1.000 | 6.34% (stored 6.34%) | 100% |
| Saved IF on unscaled research features | 0.15 | 82.6% | 23% |
| Full app path (app features + scaler + IF) | 0.41 | 23.6% | 79% |

* The saved `feature_scaler.pkl` is a StandardScaler fitted on all 3,366,264 rows, and the saved model
  expects scaled input. The app does this correctly. (This corrects finding F5 in the plan doc.)
  The V6 notebook as saved fits the IF on unscaled data and has no cell that makes this scaler, so it
  does not show how the saved files were produced.
* The real gap is the features: on the same windows the app's Isolation Forest flags 23.6% instead
  of 6.3%, and its scores correlate 0.41 with the research scores.

### E0.4 Batch-size stability (`scripts/e0_4_batch_stability.py`)
One week (2011-03-07 to 03-13, 3,695 users, 45,246 windows), research features, the app's HDBSCAN logic.
| Users per upload | Flag rate | Overlap with one big batch (Jaccard) |
| --- | --- | --- |
| All 3,695 in one batch | 18.8% | 1.00 |
| 2,000 | 14.4 to 16.7% | 0.41 to 0.43 |
| 500 | 12.7 to 13.6% | 0.24 to 0.26 |
| 60 (demo size) | 15.5 to 16.6% | 0.17 |

Two different random 60-user splits of the same week agree on only 23% of flagged windows.
The app's weekly HDBSCAN flags 13 to 19% of windows (research: 6.35%), and which windows are flagged
depends mostly on which other users happen to be in the upload.

## What this means for the rest of the plan
1. Research-model results (E1 to E4) are reproducible and can be run on the research pipeline.
2. App results must be reported separately: the app is effectively a different model.
   The gate in the plan ("does the app match the paper model?") is **not met**.
3. Paper errata candidates: the cluster count (about 23,700, not 2,763), and the injected rows
   being included in the 3,366,264 records.
4. Next step is E1: obtain the CERT answers file for the release this data came from.
