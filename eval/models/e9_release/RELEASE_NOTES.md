# BehaviorGuard E9 model: release notes (frozen 2026-12-20)

This is an evaluation release. It lives in `eval/models/e9_release/`. The app's own models in `notebooks/models/`
and the earlier `eval/results/frozen_release/` were not changed.

## What is frozen
`e9_release.joblib` is stored in five parts, because the transfer limit is 25 MB per file. Run `python reassemble.py` to rebuild it.
The script checks the sha256 against `metadata.json`. The file is one dictionary of plain scikit-learn / hdbscan objects:

| Key | What |
|---|---|
| `if_scaler`, `if_model` | global Isolation Forest (200 trees) on 18 features: the app's 10 causal features plus 8 new ones |
| `hdb_contexts` | HDBSCAN per (shift, role group), fitted offline, applied with `hdbscan.approximate_predict`; V6 risk formula |
| `v3_parts` | V3: per shift, a KMeans(4) on user profiles plus an IF per cluster (100 trees) |
| `gbm` | gradient-boosted combiner (depth 3, 200 iterations), trained on CERT r4.2 labels only |
| `ref` | training-score arrays used to turn every score into a rank (0 to 1) |
| `userday_thresholds`, `window_thresholds` | alert thresholds for fixed budgets, set on r4.2 training data |

Window score = max(rank(GBM), rank(0.3 × rank(IF) + 0.7 × rank(V3))). Alerts: at most one per user per day, raised when a window's
score is above `userday_thresholds["50"]`, the recommended budget of about 50 alerts per day per 1,000 users.

Requirements used to build it: Python 3.13, scikit-learn 1.10.0, hdbscan 0.8.44, numpy 2.5.3, pandas 3.0.5.
Load it with the same scikit-learn version. The old `notebooks/models` pickles need scikit-learn 1.3.2 and do not load in 1.10.

## Inputs
- Logon log (`date, user, pc, activity` = Logon/Logoff) and **device log** (`date, user, pc, activity` = Connect/Disconnect).
  The device log is new. Without it, the USB features are zero and USB data theft is not detected.
- The role group per user, from LDAP, with the V5 mapping.

## Performance (CERT r5.2 sealed test half: 1,000 users, 50 insiders)
- Per window: ROC-AUC 0.93. At a 5% window budget it catches 62% of malicious windows, against 20% for the frozen r6.2 IF.
- Per user-day at about 57 alerts per day per 1,000 users: 88% of malicious days (95% CI 80–94%) and 49 of 49 insiders. Precision is about 0.9%.
- Weakest case: USB data theft (CERT scenario 2), with 78% of days caught at that budget.
Full details and caveats: `eval/RESULTS_E9.md`.

## Known limits
- Trained and tested on synthetic CERT data. The GBM has seen only CERT scenarios 1–3. The unsupervised part covers other patterns.
- r5.2 was explored in earlier experiments (E8), so the test is not fully blind.
- HDBSCAN on its own is about chance. It stays in the model as one input to the combiner.
- Email, web and file activity are not scored by this model.

## Retraining (periodic, offline)
Refit IF, V3 and HDBSCAN (`scripts/e9_train_eval.py fit`), refit the GBM, and re-freeze with `scripts/e9c_freeze.py`.
The rank arrays and thresholds must always be rebuilt together with the models. Re-check recall on a held-out split before swapping in a new bundle.
