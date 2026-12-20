# ML held-out evaluation plan

## Objective

Measure the **already-fitted production candidate** on labeled CERT releases that were not included in its 3.37M-window r6.2 fit. The first pass is an evaluation only: freeze the existing IF model/scaler and do not retrain, recalibrate, or tune against test labels. Report HDBSCAN separately because it is refit per scoring batch and has no saved model artifact.

## Data and labels

- Use the three local CERT releases: r4.2, r5.2, and r6.2. The official answers archive is at `eval/data_labels/cert_answers/answers.tar.bz2`; verify its SHA-256 against `CHECKSUMS-sha256.txt` before extracting or reading labels.
- Primary target: a user-hour window containing an answer-file malicious **logon** event. Secondary target: any malicious event type that falls within an observed logon window. Keep the targets separate; the current 10 features are logon-derived and cannot be expected to detect arbitrary HTTP, file, email, or device events unless those events overlap a logon window.
- Make labels from the individual event timestamps and user IDs. Do not label every activity by an insider as malicious. Save event-to-window coverage by release, scenario, and event type before scoring.
- CERT is synthetic research data. Paper tables must name the release and avoid describing it as production telemetry.

## Test set and split

- **Primary external-data test:** use CERT r4.2 and r5.2 as test releases for the existing r6.2-trained IF artifact. These contain 170 labeled insiders (70 + 99), more than r6.2's five. The artifact/scaler remain unchanged. Their labels may be examined only after scores are generated and saved.
- Earlier E8 analyses already reported results on these releases using models refit separately on each release. Therefore, this is external to the *current saved artifact's training rows*, but not a pristine blind benchmark: report the prior E8 exposure and do not describe these releases as unseen to the research team.
- Keep r4.2 and r5.2 metrics separate, then provide pooled metrics. Never merge raw scores across releases without per-release normalization; report pooled rank metrics only as a secondary summary.
- r6.2 is the current artifact's training data and must be treated as training/in-sample only. Do not reuse it as this model's test set.
- HDBSCAN has no fitted artifact to freeze. Evaluate its fixed batch algorithm on chronological batches of r4.2/r5.2, with no labels used in clustering or parameter changes. Identify this clearly as transductive batch evaluation, distinct from applying a frozen IF model.

## Feature and model contract

- Freeze and checksum the current candidate files: `causal_isolation_forest_model.pkl`, `causal_feature_scaler.pkl`, `causal_feature_list.json`, and `causal_model_metadata.json`. Confirm metadata describes 3,366,264 r6.2 windows before scoring.
- Build user-hour counts from r4.2/r5.2 raw logons. Compute features chronologically using only the preceding 20 active windows for each user. Do not fit a new scaler or model. The only transform is the saved r6.2 scaler followed by the saved r6.2 IF model.
- Keep the locked feature order: `z_logon`, `z_pcs`, `logon_deviation`, `device_deviation`, `device_ratio`, `burst_score`, `hour_deviation`, `session_gap`, `logon_logoff_ratio`, `night_activity_flag`.
- IF threshold: use the frozen model's `predict()` output (its existing 0.06 contamination cutoff). Also report score-ranking metrics and recall at fixed alert budgets. Do not adjust this threshold based on test labels.
- HDBSCAN: use causal features on sequential weekly test batches grouped by shift × role, with the fixed V6 clustering parameters/formula (`RobustScaler` per context, minimum context size 100, `min_cluster_size=50`, `min_samples=10`, Euclidean/EOM, `risk_score > 0.6`). This is the **causal-feature V6 batch variant**, not a frozen fitted model and not an exact reproduction of notebook full-period V5 features. Do not optimize settings on r4.2/r5.2 labels.
- Also run the app's current upload-size/dynamic-parameter HDBSCAN mode as a separately labeled deployment-parity track. Never combine its metrics with the research V6 batch track.
- The initial comparison is frozen IF vs. HDBSCAN batch scoring, with the `z_logon`/`z_pcs` rule and V3 results included only where feature construction allows a fair, unchanged comparison. No method selection or model updates happen in this first test.

## Metrics and uncertainty

Report each release and the aggregate, with raw positive/negative counts:

- ROC-AUC and PR-AUC, with the positive prevalence as the PR reference.
- Precision, recall, F1, false-positive rate, and alert rate for the frozen `risk_score > 0.6` HDBSCAN flag.
- Recall, precision, and false alerts per 1,000 user-days at fixed alert budgets of 0.5%, 1%, 2%, 5%, and the observed flag rate.
- Window, user-day, and user/scenario detection rates. Keep these as distinct units.
- Confidence intervals from bootstrap resampling users or scenarios, not individual windows. With only five r6.2 insiders, show per-scenario counts and avoid narrow or overconfident intervals.
- Feature diagnostics: r6.2-vs-r4.2/r5.2 distribution shifts, missingness/cold-start rates, feature correlations, and alert rates by shift, role, release, and batch size. Do not use test labels for ablation or feature selection in this frozen-model pass.

## Leakage and reporting safeguards

- Generate and save the split manifest before scoring: release, user, timestamp bounds, scenario, counts, and a hash of each input/label file.
- Freeze and hash the existing IF model/scaler and HDBSCAN settings before scoring r4.2/r5.2. The IF model is never refit in this evaluation.
- Store row-level scores and labels separately from aggregate tables. Test labels must not be used to choose features or parameters.
- Report both the previously inspected E8 exploratory results and this frozen external-release evaluation accurately; do not overwrite or relabel the E8 outputs.
- Because the primary artifact was fit on r6.2, report r6.2 only as its training-data baseline. The primary evaluation is r4.2/r5.2 external data, with prior exploratory exposure explicitly disclosed.

## Execution order

1. Verify the answers archive checksum and parse r4.2/r5.2 event labels; produce event-to-window coverage tables.
2. Freeze input hashes, current model/scaler hashes, feature code version, and label-alignment manifest before scoring.
3. Build causal rolling-20 features for r4.2 and r5.2; assert feature order and transform with the saved r6.2 scaler/model.
4. Score and save row-level IF scores/flags before joining labels. Run fixed HDBSCAN batch variants separately without labels.
5. Join labels and calculate release-level, pooled, scenario, and workload metrics with uncertainty.
6. Save reproducible scripts, environment/version record, manifests, row scores, metrics CSVs, and a paper-ready table under `eval/`.

## Known limits before execution

- The frozen IF artifact was trained on all r6.2 windows; evaluate it on r4.2/r5.2 without retraining. It cannot produce an honest held-out r6.2 result.
- HDBSCAN refits per test batch. Its test-batch clustering is transductive by design, but it must not use malicious labels, test outcomes, or whole-period future features.
- Scenario timelines differ by release. A split manifest and positive coverage check are required to avoid empty/ambiguous test strata.
- The existing scikit-learn `hdbscan` package on this machine has an API mismatch; the prior reproduction needed a process-local compatibility shim. Pin a compatible package/runtime for the final scripted run and record it.
