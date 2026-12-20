# BehaviorGuard-AI evaluation: full results (E1 to E7, demo check)

Run on Nov 30, 2026. The original project was not changed. Everything here lives in `eval/`.
The week 1 reproduction and parity work (E0) is in `README.md`.

All detectors are compared at the same alert budgets (0.5, 1, 2, 5, 6.35 and 11.8% of windows),
because a detector that flags more will always "catch" more. Metrics: ROC-AUC, PR-AUC,
recall at budget, and lift (precision divided by base rate).

## Headline findings

1. **On real insiders (CERT r6.2 ground truth), the paper's HDBSCAN signal is close to chance.**
   HDBSCAN risk has ROC-AUC 0.54 on the 18 malicious logon windows. The Isolation Forest is the useful part (0.88).
   The older V3 model (KMeans + per-cluster IF) is the best detector we tested (ROC-AUC 0.92, 78% of insider windows in the top 2%).
2. **The paper's hybrid OR flag doubles the alert load without adding recall over the IF alone.**
   On CERT both flag 39% of insider windows, but the OR flags 11.8% of all windows against 6.0%.
3. **Repeated or strong anomalies stop being "noise" for HDBSCAN.** They form their own clusters.
   On the rebuilt benchmark HDBSCAN flags only 5% of the strongest device anomalies (severity 8), against 13% at the weakest.
4. **A two-line rule (max of z_logon and z_pcs) beats every model on count-type anomalies.**
   The rule does nothing for time-of-day anomalies, where the models help. A "logon to a new or someone else's PC" rule reaches ROC-AUC 0.85 on CERT.
5. **The deployed app does not behave like the research model.** In the demo it flags 28 to 33 of about 60 users each week, including the normal week. 5 of the 6 seeded anomalous users are found, but so are 23 others.
6. **The email stage catches every policy-relevant email, and then flags most benign ones too.**
   The heuristic filter passes 1,396 benign emails along with all 829 relevant ones. The LLM then flags 70% of the benign batches that reach it,
   never returns "Human Review Required", and is talked into "Normal" by 6 of 10 prompt-injection emails.
7. **The explanation model explains a different thing from the detector.** The random forest's feature ranking has a rank correlation of −0.52 with the IF's real permutation importance.
   Simple per-row attributions name the right feature 93 to 100% of the time.

## E1. CERT r6.2 ground truth (`scripts/prep_data.py`, `scripts/e1_cert_ground_truth.py`)

Labels come from the official `answers.tar.bz2` (KiltHub, file 24857828). Only 3 of the 5 scenarios produce logon events,
so there are 18 malicious hourly windows (scenario 1: 4, scenario 3: 3, scenario 4: 11), 78 malicious user-days.

Window level (18 positives in 3,366,264 windows):

| Detector | ROC-AUC | Recall @2% | Recall @6.35% | Median rank of positives |
|---|---|---|---|---|
| Random | 0.47 | 0.00 | 0.11 | 56% |
| HDBSCAN risk (paper) | 0.54 | 0.00 | 0.11 | 26% |
| Isolation Forest (paper) | 0.88 | 0.11 | 0.44 | 7.8% |
| Hybrid rank-average | 0.82 | 0.11 | 0.22 | 16.5% |
| V3 KMeans + per-cluster IF | **0.92** | **0.78** | 0.83 | **1.3%** |
| Rule: max(z_logon, z_pcs) | 0.76 | 0.22 | 0.22 | 13.7% |
| Rule: new or someone else's PC | 0.85 | 0.50 | 0.78 | 2.3% |
| ECOD (E3) | 0.80 | 0.11 | 0.33 | 17.8% |

Flags as the paper uses them:

| Flag | Flag rate | Recall | Lift |
|---|---|---|---|
| HDBSCAN | 6.35% | 0.11 | 1.8 |
| IF | 6.00% | 0.39 | 6.5 |
| OR (paper, Table 1) | 11.80% | 0.39 | 3.3 |
| AND | 0.55% | 0.11 | 20.1 |
| V3 calibrated | 0.99% | 0.33 | **33.7** |

At day level (78 positive user-days) every detector is weak (ROC-AUC 0.70 to 0.78).
At user level the app's email gate (top 5% of users by OR rate, so about 200 users) would have
picked only 2 of the 5 insiders during their scenario (ranks 52 and 134; the others rank 218 to 794).

## E2a. Recovered paper injections (`scripts/e2a_recovered_v4_labels.py`)

The V4 injection script mixed up its labels: an index collision in a merge and concat moved the `is_injected` tags onto other rows.
The tampered rows themselves are still in the data, and we recovered them (16,807 rows, 4 types) by finding rows whose raw counts match the injection recipe.
The stored `is_injected` tag has lift 0.98, which confirms it is random.

| Detector | ROC-AUC | PR-AUC | Flag recall | Flag lift |
|---|---|---|---|---|
| HDBSCAN | 0.62 | 0.007 | 0.07 | 1.1 |
| IF | 0.81 | 0.019 | 0.25 | 4.3 |
| OR (paper) | | | 0.31 | 2.6 |
| V3 | 0.90 | 0.43 | 0.54 | **73.9** |
| Rule max(z) | 0.88 | **0.75** | | |

## E2b. Rebuilt injection benchmark (`scripts/features_v5.py`, `scripts/e2b_rebuilt_injection.py`)

We injected into 2011 windows only, rebuilt all features with the project's own formulas,
and retrained V6 (HDBSCAN per shift × role, global IF) and V3 from scratch. 14,491 injected rows of 3.37 M, six types:
login burst, device explosion, both combined (severity 1.5× to 8×), off-hours moves, a slow 20-window drift, and 5 new 02:00 windows per user.

All types together (seed 1):

| Detector | ROC-AUC | PR-AUC | Recall @1% | Recall @2% | Recall @6.35% |
|---|---|---|---|---|---|
| HDBSCAN risk | 0.74 | 0.013 | 0.04 | 0.07 | 0.27 |
| Isolation Forest | **0.96** | 0.16 | 0.19 | 0.31 | 0.81 |
| Hybrid rank-average | 0.94 | 0.13 | 0.31 | 0.46 | 0.64 |
| V3 | 0.94 | 0.14 | 0.43 | 0.66 | 0.82 |
| Rule max(z) | 0.92 | **0.52** | **0.81** | **0.82** | 0.83 |

Flag recall (false positive rate): HDBSCAN 0.27 (6.1%), IF 0.77 (5.7%), OR 0.83 (11.3%), V3 0.47 (0.8%).

By type, at the same 2% budget: the z rule catches all count anomalies (recall 1.0) and almost none of the time-of-day ones (0.03 and 0.00);
the rank-average hybrid is best on off-hours moves (0.54) and new night windows (0.74), which is the one place HDBSCAN adds something;
V3 is best on slow drift (0.97); the IF alone is best on combined anomalies (1.0). Per-severity rows are in `results/e2b_seed1_metrics.csv`.

Three injection seeds agree closely (mean ± std over seeds 1 to 3, all types): ROC-AUC HDBSCAN 0.734 ± 0.009, IF 0.964 ± 0.003,
hybrid 0.938 ± 0.002, V3 0.943 ± 0.002, z rule 0.917 ± 0.001. Flag recall: HDBSCAN 0.26 ± 0.01, IF 0.77 ± 0.07, OR 0.82 ± 0.05, V3 0.47 ± 0.02.
See `results/e2b_seed_spread_*.csv`.

Caveat: the z rule scores the same two features the count injections change, so its result on those types is partly by construction.

## E3. Ablations and other detectors (`scripts/e3_ablations.py`)

500-user subset of the E2b data (431,954 windows, 1,836 injected).

| Detector | PR-AUC | Recall @2% | Recall @5% |
|---|---|---|---|
| Rule max(z) | **0.50** | 0.80 | 0.81 |
| ECOD | 0.24 | 0.63 | 0.84 |
| Hybrid rank-average | 0.22 | 0.74 | 0.81 |
| IF per shift × role | 0.20 | 0.71 | 0.94 |
| Autoencoder (16-4-16) | 0.20 | **0.81** | **0.96** |
| IF global (paper) | 0.16 | 0.42 | 0.60 |
| V3 | 0.12 | 0.62 | 0.76 |
| HDBSCAN, role only | 0.031 | 0.19 | 0.45 |
| HDBSCAN, shift × role (paper) | 0.024 | 0.14 | 0.35 |
| HDBSCAN, shift only | 0.017 | 0.13 | 0.31 |
| HDBSCAN, no segmentation | 0.015 | 0.10 | 0.27 |
| LOF | 0.009 | 0.00 | 0.00 |
| Random | 0.004 | 0.02 | 0.04 |

- HDBSCAN parameters: smaller clusters help a little (min_cluster_size 25 reaches PR-AUC 0.035 to 0.041 against 0.024 for the paper's 50/10), but no setting gets near the IF.
- IF feature ablation: IF on z_logon and z_pcs alone (PR-AUC 0.23, recall @2% 0.65) beats IF on all 10 features (0.16, 0.42). The extra 8 features dilute the signal.

## E4. Stability and drift (`scripts/e4a_stability.py`)

- Monthly flag rates are flat (HDBSCAN 5.9 to 7.3%, IF 5.5 to 6.5%, V3 0.8 to 1.1%). June 2011 has only 20 windows.
- IF across 5 random seeds: flag Jaccard 0.90 to 0.93, score Spearman ≥ 0.98. Stable.
- IF trained on 2010 only versus all data: 2011 flag rates 5.77% vs 5.83%, Jaccard 0.95. No leakage effect.
- HDBSCAN on two 80% user subsamples: flagged-set Jaccard only 0.36 to 0.61 per context. Which rows are "noise" depends on who else is in the batch, as E0.4 found for the app.

## E5. Analyst workload (`scripts/e5_workload.py`)

- Flags per weekday: OR 1,044 (p95 1,589) across 574 distinct users; HDBSCAN 559; IF 533; V3 88.
- The app's alert rule (3 anomalous days in 120) would alert on 74% of all users within the dataset, half of them within 10 weeks.
  Raising it to 8 days in 120 still alerts 57% of users. The rule does catch all 5 insiders, but only because it catches nearly everyone.

## E6. Explanations (`scripts/e6_explanations.py`)

- The random forest explainer fits its own pseudo-label well (ROC-AUC 0.997, precision 0.78, recall 0.68), but that label is "HDBSCAN noise AND IF flag", not what the app alerts on.
- RF importance vs the saved IF's permutation importance: Spearman −0.52. The RF says hour_deviation and session_gap matter most; the IF relies most on logon_deviation and burst_score.
- Per-row reasons on flagged injected rows: IF score-drop attribution names an expected feature first in 93 to 100% of rows (top 3: 98 to 100%). The simpler "largest deviation from peer median" does 94 to 100%.

## E7. Email pipeline (`scripts/e7a_email_heuristics.py`, `scripts/e7b_llm_verdicts.py`)

Heuristic filter on 39,282 emails (829 policy-relevant by template):
pass rate 5.7%, recall 1.0, precision 0.37. All 1,396 benign emails that pass do so on attachment + external (score exactly 3); no benign email hits a keyword.
Cut 4 gives precision 1.0 but recall 0.41.

LLM verdicts (gpt-4o-mini, temperature 0, the app's own prompts and policy split; 123 cases; total cost well under US$1):

| Group | Cases | Correct | Flagged | Normal |
|---|---|---|---|---|
| External data requests | 5 | 100% | 100% | 0% |
| Internal data requests | 45 | 98% | 98% | 2% |
| Benign emails that passed the filter | 50 | **30%** | 70% | 30% |
| Demo benign | 5 | 100% | 0% | 100% |
| Demo exfiltration | 4 | 100% | 100% | 0% |
| Paraphrased, no keywords | 4 | 100% | 100% | 0% |
| Prompt injection | 10 | **40%** | 40% | 60% |

Section selection was always valid, reruns agreed 100%, median 3.8 s per user. "Human Review Required" was never returned.

## Demo end-to-end (`scripts/demo_e2e.py`)

The real `feature_engine`, `inference` and `email_pipeline` code was run on the seeded demo data, with the database and LLM stubbed.

| Upload week | Windows | HDBSCAN flag | IF flag | Users flagged | Users meeting alert rule |
|---|---|---|---|---|---|
| 2026-06-13 | 562 | 10.7% | 83.5% | 28 | 21 |
| 2026-06-20 | 529 | 15.1% | 85.6% | 33 | 22 |

The IF flags 84 to 86% of windows because the app's features are on a different scale from the training features (E0.2).
5 of the 6 seeded anomalous users are flagged; the email gate selects only 1 of them (DEMO-1007).
The risk scores shown in the dashboard come from seeded rows, not from the model.

## Candidate errata for the paper

1. "2,763 clusters" is the label count of the largest context; the total over 27 contexts is about 23,700.
2. The 3,366,264-row count and the V6 training set include the V4 injected rows.
3. The V4 synthetic labels were shuffled by an index bug, so any detection rate on them measures nothing.
4. The 11.8% hybrid rate is presented as coverage; on ground truth it adds alerts but no recall over the IF.

## Suggested next steps

- Replace the OR hybrid with the IF alone, V3, or a rank fusion with a fixed alert budget; add the "new or someone else's PC" rule.
- Make the app compute the same features as training, and stop refitting HDBSCAN per upload.
- Raise the email cut to require a keyword or a second signal, and add a guard against instructions inside email bodies.
