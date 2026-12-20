# V6 HDBSCAN baseline and validation record

## Which output is the paper's primary flag?

The latest research notebook is `notebooks/V6.ipynb`. Its primary `anomaly_flag` is HDBSCAN-only:

```python
risk_score = 0.6 * (cluster == -1) + 0.4 * (1 - cluster_probability)
anomaly_flag = risk_score > 0.6
```

The notebook fits one HDBSCAN per shift × role group, skips groups smaller than 100 rows, and uses `min_cluster_size=50`, `min_samples=10`, Euclidean distance, and EOM selection after fitting a `RobustScaler` on that group. Isolation Forest is a separate comparison signal. The later “High confidence anomaly” is the intersection of HDBSCAN noise and IF anomaly, not the primary flag. V6 does not apply a 1% alert rule.

The application had drifted from this definition: it OR-ed HDBSCAN and IF. `app/services/inference.py` now sets the main `anomaly_flag` from HDBSCAN risk alone and keeps `if_anomaly` as a separate diagnostic. Its online clustering still uses smaller, dynamic per-upload groups; this remains a research/app parity gap and means app rates should not be presented as the notebook's rate.

## Baseline rates and labeled metrics already recorded

The checked-in V6 notebook output has 3,366,264 windows and 213,628 HDBSCAN flags: **6.346%**. It also shows **6.00%** IF flags and **0.55%** intersection (“High confidence”). These are outputs on the data used to fit the per-context clustering, not an independent test score.

The existing evaluation record in `eval/RESULTS.md` reports these separate results:

| Dataset / measure | HDBSCAN result | Interpretation |
|---|---:|---|
| CERT r6.2, 3,366,264 windows, 18 labeled malicious windows | ROC-AUC 0.537; PR-AUC 0.000006 vs 0.00000537 base rate | Near-chance ranking on this very sparse label set |
| CERT fixed flag (`risk_score > 0.6`) | 6.347% flagged; recall 11.11%; FPR 6.35%; precision 0.000941%; lift 1.75 | 2 of 18 malicious windows found; most alerts are negatives |
| Rebuilt injection benchmark, three seeds | ROC-AUC 0.734 ± 0.009; flag recall 0.26 ± 0.01; FPR 0.061 ± 0.000 | Controlled synthetic signal; not a substitute for real insider labels |

These were the earlier r6.2-only E1 results. The repository now includes the official answer archive and r4.2/r5.2 logon data; newer E8 results are summarized below. E1 is still an older, separately prepared evaluation artifact, not a replacement for reproducing E8 under a frozen split.

## New labeled data and E8 results

The repository now contains `eval/data_labels/cert_answers/answers.tar.bz2`, with source/checksum notes in `eval/data_labels/MANIFEST.md`, plus CERT r4.2 and r5.2 logon/role data. The E8 scripts aligned the answer events to user-hour windows and evaluated 174 insiders across the three releases. The pooled table includes 5,855,131 windows and 763 malicious logon windows (0.0130% prevalence).

| Pooled logon-window result | HDBSCAN V6 |
|---|---:|
| ROC-AUC / PR-AUC | 0.7805 / 0.000589 |
| Random PR-AUC baseline | 0.000130 |
| Recall in top 1% / 2% / 6.35% | 4.06% / 13.89% / 38.93% |
| Fixed `risk_score > 0.6` flag rate | 5.262% |
| Fixed-flag recall / FPR | 38.53% / 5.26% |
| Fixed-flag precision | 0.0954% |

At the same pooled ranking task, IF has ROC-AUC 0.8929 and PR-AUC 0.001001; V3 has 0.9315 and 0.006297; rank-average fusion has 0.9194 and 0.002193. These comparisons make HDBSCAN a useful baseline, but not the leading detector in this evaluation.

**These E8 numbers are not held-out test metrics.** The script fits the unsupervised models on each complete release and scores those same rows. Its V5 feature builder also uses full-period per-user means, so future observations enter earlier-window features. The pooled analysis ranks scores within each release before combining them; it does not test cross-release transfer. Use these numbers as broader labeled, in-sample characterization, then rerun with causal features and a frozen user/time/scenario split before paper claims.

## First rate-reduction candidate (not yet selected)

The existing parameter sweep (`eval/results/e3_hdbscan_param_grid.csv`) used a 500-user subset of the synthetic benchmark. Compared with the V6 `50/10` setting, `min_cluster_size=25`, `min_samples=5` recorded:

| Setting | Noise / flag rate | PR-AUC | Recall at 2% alert budget |
|---|---:|---:|---:|
| V6 `50/10` | 6.67% | 0.0243 | 13.62% |
| Candidate `25/5` | 3.60% | 0.0348 | 22.93% |

This is a promising candidate for validation, not a final configuration: it was selected from the same benchmark sweep and subset, so reporting it as held-out performance would be biased. Lowering the fixed `risk_score` cutoff alone is also not a principled fix; HDBSCAN noise already contributes 0.6 and normally crosses the current `>0.6` rule. Any cutoff or parameter choice must be selected on validation data and reported once on a separate untouched test set.

## Next research validation steps

1. Verify the newly added CERT answers archive against its publisher checksum; rerun E8 label alignment and preserve input hashes, versions, and commands.
2. Split by time or scenario before tuning. Keep the held-out test scenarios untouched while comparing the notebook baseline with candidates such as `25/5`.
3. Report flag rate, precision, recall, FPR, PR-AUC, ROC-AUC, and recall at fixed alert budgets (1%, 2%, 5%, and the baseline rate). Include confidence intervals and counts of positive cases.
4. Measure stability across seeds, user subsets, and time periods. Report app batch-size behavior separately from full-population research results.
5. Once a candidate is selected using validation only, score the frozen candidate once on the held-out test set and record the metrics in the paper's results table.

The labels are now available locally. The remaining blocker for final paper metrics is a leakage-safe held-out evaluation using the causal feature contract; the current E8 evaluation is full-release/in-sample. Demo upload CSVs remain unlabeled and cannot establish false-positive rates.
