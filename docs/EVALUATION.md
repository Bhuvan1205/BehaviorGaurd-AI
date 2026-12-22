# Evaluation: methodology, results and threats to validity

This page is the research summary. Experiment-level detail is in `eval/docs/` (testing pipeline, all results, findings, fixes) and `eval/RESULTS*.md`.

## 1. Research questions

| | Question | Experiments |
|---|---|---|
| RQ1 | Does context (shift, role, personal history) improve unsupervised insider detection? | E1, E3, E8, E9 ablations |
| RQ2 | Which detector carries the signal, and does combining detectors help? | E1, E3, E8, E9 |
| RQ3 | What do catches look like at a realistic analyst workload? | E5, E9b, E10 |
| RQ4 | Can the pipeline score live event streams without losing accuracy? | E4, E9c |
| RQ5 | Is a policy-grounded LLM a reliable second stage for email? | E7 |

## 2. Data

- **CERT Insider Threat Test Dataset.** Releases r4.2 (1,000 users, 70 insiders, scenarios 1–3), r5.2 (2,000 users, 99 insiders, scenarios 1–4) and r6.2 (4,000 users, 5 insiders). The official `answers.tar.bz2` lists every malicious event. Source: Lindauer (2020), CMU KiltHub, [doi:10.1184/R1/12841247.v1](https://doi.org/10.1184/R1/12841247.v1), listed as CC BY 4.0 (see also `license.txt` inside the answers archive). Checksums were verified against the publisher.
- **Synthetic data.** Insiders follow scripted scenarios. Results describe CERT, not a real organization.
- **Not redistributed here.** Download the data from KiltHub; [`eval/docs/DATA_MANIFEST.md`](../eval/docs/DATA_MANIFEST.md) lists the expected files and checksums.

## 3. Labels and units of analysis

Labels come only from the answer key, matched to user-hour windows. They are reported at several levels and never mixed:

| Level | Positive when |
|---|---|
| Logon window | the user-hour contains a malicious logon/logoff |
| Observable window (E9 primary) | the user-hour contains a malicious logon **or USB** event |
| User-day | the day contains a malicious observable event |
| Insider | the user is in the answer key |

The paper's own synthetic labels (`is_injected`) are **not used**: an index collision in the injection script shuffled them (E2a).

## 4. Protocol

| Stage | Fit | Choices made on | Reported on |
|---|---|---|---|
| E0–E7 | r6.2 (as the paper did) | – | r6.2 in-sample (descriptive only) |
| E8 | each release, unsupervised | – | same release (exploratory) |
| Frozen release | r6.2 | – | r4.2, r5.2 (external releases) |
| **E9** | **r4.2** (the combiner also uses r4.2 labels) | **r5.2 validation half** (49 insiders) | **r5.2 sealed half** (50 insiders) |
| **E10 A** | r4.2 | r5.2 validation half | r5.2 other half (third use, disclosed) |
| **E10 B** | r4.2 + r5.2 | same choices | r4.1, r5.1, r6.2 (not used by any E9 or E10 fit or choice) |
| **E10 C** | 4 of 5 user folds of r4.2 + r5.2 | same choices, fixed in every fold | the remaining fold, in turn |

- **Split:** by user, stratified by scenario, seed 2026 (`eval/results/e9/e9_split_r52.csv`).
- **No leakage by construction:** features use past events only; V3 profiles use each user's first 60 days; HDBSCAN, IF and the combiner are fitted on r4.2; thresholds are training-score quantiles.
- **One look at the test set:** `e9_final_test.py` refuses a second run. The test half was used once more each for E9b (the user-day rule, chosen on validation) and for the E9c streaming parity check, with the window model unchanged. Both extra uses are disclosed.
- **Uncertainty:** bootstrap over users (300 resamples on the test set); 95% percentile intervals.
- **Baselines:** random, a night-hour rule, the original-feature IF, the frozen release IF, HDBSCAN, and the paper's OR hybrid.

## 5. Results

Headline (sealed test): ROC-AUC **0.93 (0.91–0.95)** vs 0.83 for the frozen model. Recall at a 5% window budget is **0.62 (0.50–0.74)** vs 0.20. At ~57 user-day alerts/day per 1,000 users, **88% (80–94%)** of malicious days are caught, and all 49 insiders with observable activity. All tables are in [ML_PROGRESS.md](ML_PROGRESS.md).

| RQ | Answer |
|---|---|
| RQ1 | Yes, with causal features. Personal rarity features and USB features raised IF AUC 0.73 → 0.86, and shift-wise peer groups (V3) were the best single detector |
| RQ2 | IF and V3 carry the signal; HDBSCAN is near chance on new data. A learned combiner plus an unsupervised fallback gave the best result |
| RQ3 | One alert per user-day: 88% of malicious days at ~57 alerts/day/1,000 users, but precision is under 1% |
| RQ4 | Yes: 99.3% score parity with batch, identical recall, 45 ms per hourly batch |
| RQ5 | Not yet. Heuristic recall was 1.0, but the LLM flagged 70% of benign batches and was fooled by 6/10 prompt injections |

### E10 (December 22, 2026)

E10 ranks user-days with logon, USB, file, email and web features. On held-out r5.2 users at 5 alerts a day per 1,000 users it catches **68% (55–78%)** of malicious days against 16% (11–23%) for E9, and **17% (11–24%)** of alerts are real against 4% (3–6%).

| Test | What it checks | Insider cases | Days caught at 10 alerts/day: E10 | E9 | Alerts that are real: E10 | E9 |
|---|---|---|---|---|---|---|
| **A. New company, held-out users** | Train on r4.2, test on half of r5.2's users | 51 | **76% (65–85%)** | 19% (13–26%) | **9.5%** | 2.4% |
| **B. Releases not used to build E9 or E10** | Train on r4.2 + r5.2, test on r4.1, r5.1 and r6.2 | 12 | **78%** | 20% | **0.4%** | 0.1% |
| **C. Known company, new users** | 5-fold cross-validation by user over r4.2 + r5.2 | 169 | **96% (94–98%)** | 30% (26–34%) | **14.4%** | 4.5% |

Protocol, all budgets, ablations and caveats are in [`eval/RESULTS_E10.md`](../eval/RESULTS_E10.md).

## 6. Threats to validity and disclosures

- **Corrections to the published paper.** (a) The injection labels were invalid (index bug); the injected rows are also inside the paper's 3,366,264-row count and V6 training data. (b) "2,763 clusters" is the count for the largest context; the total is ≈ 23,700. (c) 11.8% is a flag rate, not coverage. (d) The research V5/V6 features look ahead in time.
- **Releases explored before the split.** E8 looked at r4.2 and r5.2 with other models before E9 was designed. The E9 test is held out from E9's choices, but it is not blind.
- **E10 reuses the r5.2 test half.** It was already scored for E9, E9b and E9c. No E10 choice used it, but the features were designed by people who knew the CERT scenarios. Test B uses releases that no E9 or E10 fit or choice touched, but it has only 12 insiders, and the original V6 model was trained on r6.2.
- **Synthetic giveaways.** Some CERT traces separate insiders too cleanly, such as keylogger sites that only insiders visit, or sending mail from a colleague's PC. Removing the rare-website features did not change E10's result (68% of days at 5 alerts a day either way).
- **Precision depends on how common insiders are.** About 5% of r5.2 users are insiders. In r4.1, r5.1 and r6.2 together it is 12 of 7,000, and E10's precision at 10 alerts a day drops to 0.4%. Recall is the safer number to compare across tests.
- **Small samples.** r6.2 has 5 insiders and the E9 test half has 50, so recall intervals are about ±12 points.
- **Synthetic, scripted insiders.** Real insiders, real logs (VPN, shared accounts, cloud) and other attack types may behave differently.
- **Training scenarios.** The combiner saw scenarios 1–3 only. The unsupervised fallback is what catches scenario 4.
- **Inputs.** V6 and E9 score only logon and USB. E10 adds file, email and web metadata; page, file and email text is never read (email has its own stage).
- **Runtime rebuild.** The app's model copy was refit for scikit-learn 1.3.2. Validation user-day recall at the default budget is 0.49 vs 0.52 for the evaluated build (scores correlate at 0.989); the test half was not re-scored.

## 7. Reproducing the results

1. Download r4.2, r5.2, r6.2 and `answers.tar.bz2` from KiltHub. Place them as described in `eval/docs/01_TESTING_PIPELINE.md` §1.1.
2. Use Python 3.11+ with the versions in `eval/models/e9_release/metadata.json`.
3. Run the scripts in order: `e9_prep.py` → `e9_train_eval.py fit` → `e9_cache_scores.py` → `e9_final_test.py` (refuses a second run) → `e9b_userday.py` → `e9c_freeze.py` / `e9c_stream.py` / `e9c_parity.py`. Earlier experiments: `eval/scripts/e0_*` … `e8_*`.
4. E10: follow the commands at the end of `eval/RESULTS_E10.md`. `e10_final_test.py` refuses a second run of each part.
5. Rebuild the charts: `python eval/scripts/make_readme_charts.py eval/results/e9 docs/images/charts` and `python eval/scripts/make_e10_charts.py eval/results/e10 docs/images/charts`.
