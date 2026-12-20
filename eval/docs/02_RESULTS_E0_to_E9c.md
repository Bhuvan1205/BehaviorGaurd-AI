# 2. All results, E0 to E9c

Detailed write-ups: `eval/README.md` (E0), `eval/RESULTS.md` (E1–E7 and the demo), `eval/RESULTS_E8.md`,
`eval/results/frozen_release/TEST_METRICS.md`, `eval/RESULTS_E9.md` (E9, E9b, E9c). This page collects the key tables.

## Timeline

| Step | Date | Question | Short answer |
|---|---|---|---|
| E0 | Nov 30 | Does the paper reproduce, and does the app match it? | Paper reproduces. The app did not match (feature skew, batch-dependent HDBSCAN) |
| E1 | Nov 30 | How does it do on real CERT r6.2 insiders? | IF useful (AUC 0.88), HDBSCAN near chance (0.54), V3 best (0.92). Only 5 insiders |
| E2a/E2b | Nov 30 | Synthetic injections | The paper's injection labels were shuffled by a bug. On rebuilt injections IF 0.96, HDBSCAN 0.73 |
| E3 | Nov 30 | Ablations, other detectors | Simple rules and the autoencoder beat the paper's IF on injections. HDBSCAN weakest |
| E4 | Nov 30 | Stability | IF stable. HDBSCAN noise depends on who else is in the batch |
| E5 | Nov 30 | Analyst workload | OR flag: about 1,000 flags per weekday. App alert rule alerts 74% of users |
| E6 | Nov 30 | Explanations | The RF explainer disagrees with the IF (Spearman −0.52). Per-row attribution works |
| E7 | Nov 30 | Email stage | Catches all relevant emails but flags 70% of benign batches; prompt injection fools it 6 times in 10 |
| E8 | Dec 19 | More insiders (r4.2 + r5.2 + r6.2 = 174) | HDBSCAN 0.78, IF 0.89, V3 0.93. USB theft invisible to logon features |
| Frozen release | Dec 19–20 | Frozen r6.2 IF on r4.2/r5.2 | Recall 53–55% at 7–9% FPR. Methodology clean, but not good enough |
| E9 | Dec 20 | Improve with a proper split | Sealed test: recall at 5% budget 62% vs 20% for the frozen model |
| E9b | Dec 20 | One alert per user-day | 88% of malicious days and 49/49 insiders at about 57 alerts a day per 1,000 users |
| E9c | Dec 20 | Can it run live? | Yes: 99.3% of scores identical to batch, same recall, 45 ms per hourly batch |

## E0. Reproduction and app parity (r6.2)

| Check | Result |
|---|---|
| V6 HDBSCAN noise rate | 6.33% rerun vs 6.35% paper; 99.3% row agreement |
| V6 IF flag rate | 6.00%, exact reproduction |
| Paper's "2,763 clusters" | that is the largest single context; the true total is about 23,700 |
| App features vs research features | 8 of 10 differ (Spearman as low as −0.70); the app's IF flagged 23.6% vs 6.3% |
| App HDBSCAN batch dependence | a 60-user upload agrees with one big batch on only 17% of flags (Jaccard) |

## E1. CERT r6.2 ground truth (18 malicious logon windows, 5 insiders)

| Detector | ROC-AUC | Recall @2% |
|---|---|---|
| Random | 0.47 | 0.00 |
| HDBSCAN risk (paper) | 0.54 | 0.00 |
| Isolation Forest (paper) | 0.88 | 0.11 |
| V3 | **0.92** | **0.78** |
| Rule: new or someone else's PC | 0.85 | 0.50 |

The paper's OR flag doubled alerts (11.8% vs 6.0%) for the same recall as the IF alone (0.39).

## E2. Injections
- **E2a:** the stored `is_injected` tag has lift 0.98, so it is effectively random. On the 16,807 tampered rows we recovered: V3 AUC 0.90, IF 0.81, HDBSCAN 0.62.
- **E2b** (rebuilt, 3 seeds): IF 0.964 ± 0.003, V3 0.943, hybrid rank-average 0.938, HDBSCAN 0.734. Strong repeated anomalies form their own HDBSCAN clusters and stop being "noise".

## E3–E7 in one line each
- **E3:** on injections, the max(z) rule (PR-AUC 0.50) and an autoencoder beat the paper's global IF (0.16). Using all 10 features dilutes the IF compared with 2.
- **E4:** monthly flag rates are flat. IF seeds agree (Jaccard 0.90–0.93). HDBSCAN subsamples agree only 0.36–0.61.
- **E5:** OR flag about 1,044 flags per weekday. The app's "3 anomalous days in 120" rule alerts 74% of users.
- **E6:** the RF explainer learns a different target. Per-row IF attribution names the right feature 93–100% of the time.
- **E7:** the email heuristic has recall 1.0 and precision 0.37. The LLM flags 70% of benign batches, never returns "Human Review Required", and is fooled by 6 of 10 prompt injections.
- **Demo:** the app flagged 28–33 of about 60 users each week, including the normal week, because its IF flagged 84–86% of windows (feature skew).

## E8. 174 insiders (pooled r4.2 + r5.2 + r6.2, 763 malicious logon windows; models refit per release)

| Detector | ROC-AUC | Recall @6.35% | Recall @11.8% |
|---|---|---|---|
| HDBSCAN risk (paper) | 0.78 | 0.39 | 0.60 |
| Isolation Forest (paper) | 0.89 | 0.39 | 0.66 |
| Hybrid OR flag (paper) | 0.90 | 0.40 | 0.64 |
| Hybrid rank-average | 0.92 | 0.66 | 0.73 |
| V3 | **0.93** | **0.75** | **0.85** |

Scenario 2 (USB data theft) has no malicious logons, so logon features cannot see it.

## Frozen release test (r6.2 causal IF, unchanged, on r4.2 / r5.2 logon windows)

| | r4.2 | r5.2 |
|---|---|---|
| IF recall at its own cut (95% CI, resampling users) | 55% (45–66%) | 53% (47–60%) |
| IF false-positive rate | 7.2% | 9.2% |
| IF precision | 0.16% | 0.20% |
| IF ROC-AUC | 0.90 | 0.89 |
| App HDBSCAN recall / AUC | 21% / 0.66 | 28% / 0.74 |
| FPR needed for 90% recall (IF) | about 22% | about 22% |

On r4.2 the plain night-hour rule caught 59% at 3.4% FPR, better than the IF. Verdict: correct and honest numbers, so lock them as a baseline, but not good enough.

## E9. Improved model (train r4.2 → validate r5.2 half A → sealed test r5.2 half B)

Sealed test, 1,000 users, 50 insiders, 801 malicious observable windows. All models are on the same windows.

| Model | ROC-AUC (95% CI) | Recall @2% | Recall @5% (95% CI) | Recall @10% | Insiders caught @5% | Precision @5% |
|---|---|---|---|---|---|---|
| **E9 final** | **0.93 (0.91–0.95)** | **0.41** | **0.62 (0.50–0.74)** | **0.78** | **49/49** | **0.88%** |
| E9 unsupervised IF + V3 only | 0.85 | 0.34 | 0.42 | 0.54 | 48/49 | 0.54% |
| IF, app + new features | 0.86 | 0.15 | 0.33 | 0.50 | 49/49 | 0.41% |
| V3, app + new features | 0.83 | 0.32 | 0.42 | 0.49 | 48/49 | 0.57% |
| IF, app features only | 0.73 | 0.10 | 0.17 | 0.27 | 46/49 | 0.20% |
| Frozen release IF (r6.2) | 0.83 (0.80–0.86) | 0.11 | 0.20 (0.15–0.25) | 0.38 | 37/49 | 0.29% |
| HDBSCAN, frozen | 0.52 | 0 | 0 | 0 | 0/49 | – |
| Night rule | 0.34 | 0.07 | 0.12 | 0.14 | 22/49 | 0.12% |
| Random | 0.50 | 0.01 | 0.04 | 0.08 | 20/49 | 0.06% |

Recall by scenario at 5%, E9 vs frozen IF: scenario 1 94% vs 20%, scenario 2 48% vs 25%, scenario 3 63% vs 19%, scenario 4 80% vs 8%.
Validation gave the same ranking with lower numbers (E9 final AUC 0.92, recall 0.46 at 5%), so expect about 0.45–0.65 on new data.
Feature ablation on validation, IF AUC: 0.84 with all features, 0.79 without USB, 0.81 without the PC features, 0.74 with app features only.

## E9b. One alert per user-day (sealed test, 312 malicious observable user-days)

| Alerts/day per 1,000 users | E9: days caught (95% CI) | Insiders | Precision | Frozen IF: days caught | Insiders |
|---|---|---|---|---|---|
| ~7 | 34% (24–43%) | 37/49 | 2.9% | 6% | 15/49 |
| ~24 | 52% (41–63%) | 42/49 | 1.3% | 18% | 34/49 |
| **~57** | **88% (80–94%)** | **49/49** | **0.9%** | 29% | 39/49 |
| ~106 | 96% (91–100%) | 49/49 | 0.5% | 47% | 42/49 |

Median delay from an insider's first malicious day to their first alert: 0 days. At about 57 a day, 52% of all users get an alert at some point in 17 months.

## E9c. Live scoring (replay of 2.6 M r5.2 events, sealed-test users)

| Check | Result |
|---|---|
| Window scores identical to batch | 99.3% (99.9% after a user's first 60 days); correlation 0.999 |
| Window ROC-AUC, stream vs batch | 0.9323 vs 0.9325 |
| User-day recall at every budget | identical (for example 87.5%, 49/49 at about 57 alerts a day) |
| Alert volume, stream vs batch | +0.7% |
| State update per event | 7.4 µs |
| Features per closed window | 18 µs |
| Scoring one hour's closed windows | median 45 ms, 95th percentile 82 ms, max 224 ms |
| One window scored alone | 23 ms |
| Throughput (one core) | about 1,760 windows per second |
