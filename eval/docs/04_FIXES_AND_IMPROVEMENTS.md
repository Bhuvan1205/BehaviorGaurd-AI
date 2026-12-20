# 4. Fixes and improvements applied

There are two kinds. (A) App fixes made on Dec 19 (committed Dec 20). (B) Improvements built and tested in `eval/` (E9–E9c); since Dec 20 they are
also in the app behind `BEHAVIORGUARD_MODEL=e9`.

## A. App fixes (Dec 19)

| Fix | File | What changed | Evidence it was needed |
|---|---|---|---|
| Causal, research-matching features | `app/services/feature_engine.py` | Removed zero-clipping, the −0.5 offsets, the std floor and the circular-hour shift. Baselines are now the mean and std of the previous 20 windows. A first window gets a neutral baseline | E0.2: 8 of 10 features differed; app IF flagged 23.6% vs 6.3% |
| Retrained IF on causal features | `tools/train_causal_iforest.py`, `notebooks/models/causal_*` | IF trained on r6.2 with the same causal features the app computes, plus a parity check against the online calculator | Feature skew (E0) |
| Primary flag aligned with V6 | `app/services/inference.py` | `anomaly_flag` = HDBSCAN risk > 0.6 alone; the IF is a separate diagnostic | The app had OR-ed both (paper mismatch) |
| Frozen-release external test | `eval/scripts/frozen_release_eval.py`, `eval/results/frozen_release/` | The causal IF scored unchanged on r4.2/r5.2 | Reviewed in this work: numbers reproduce exactly |

The review of that release found it methodologically clean (no leakage, threshold fixed in training) but too weak for the goal:
53–55% recall at 7–9% FPR. The app's primary rule (HDBSCAN) was weaker still, at 21–28%.

## B. Built and tested in eval/ (E9–E9c)

| Improvement | What | Effect on the sealed test |
|---|---|---|
| Proper split | Train r4.2, validate on half of r5.2's users, seal the other half; thresholds from training scores only | Trustworthy numbers with confidence intervals |
| USB events as input | Device log added; hours with only USB activity become windows | Makes USB data theft (scenario 2) visible |
| 8 new causal features | new PC, someone else's PC, personal hour and weekend rarity, USB rarity, USB daily burst, USB at unusual hours | IF AUC 0.73 → 0.86 |
| HDBSCAN fitted once and frozen | Fit offline per shift × role; new windows via `approximate_predict` | No more batch dependence; enables live scoring. It contributes little signal |
| V3 kept, extended | KMeans profiles from each user's first 60 days (no look-ahead), per-cluster IF with the new features | V3 AUC 0.76 → 0.83 |
| OR flag → learned combiner + hybrid | max(rank(GBM trained on r4.2), rank(0.3 IF + 0.7 V3)) | AUC 0.93; recall at 5% 0.62 vs 0.20 for the frozen model |
| Fixed alert budgets | Thresholds = training-score quantiles; budgets stated in alerts per day | Alert volume is predictable and set in advance |
| One alert per user per day | Day score = highest window score; at most one alert per user per day | 88% of malicious days and 49/49 insiders at about 57 alerts a day per 1,000 users |
| Frozen release bundle | `eval/models/e9_release/` (5 parts, sha256, metadata, release notes) | Reproducible, versioned model |
| Streaming scorer | Per-event state, windows close hourly, micro-batch scoring | Same recall as batch, 45 ms per hourly batch, about 1,760 windows/s per core |

## C. What was tried and not adopted

- **Rank-average weights including HDBSCAN.** Tuned on validation, HDBSCAN got weight 0.
- **Logistic-regression combiner.** Worse than the GBM on validation (AUC 0.86 vs 0.91).
- **GBM alone.** It missed scenario 4, which is absent from training (recall 0.34 at 5% on validation). Taking the max with the unsupervised part fixed this (0.86).
- **User-day rules other than the max:** mean of the top two windows, max plus a count bonus, and a learned day model. None beat the plain max on validation.

## D. Next fixes (1 and 2 done on Dec 20: E9 behind a switch, raw logon/USB ingestion and live scoring)

1. Port the E9 window scorer, the user-day alert rule and the streaming loop into the app (`feature_engine.py`, `inference.py`, `batch_pipeline.py`), behind a flag.
2. Add device (USB) log ingestion to the upload/stream API and database.
3. Stop using HDBSCAN as the primary alert rule. Keep it as a descriptive context stage and a combiner input.
4. Harden the email stage: require a keyword or second signal before the LLM, and guard against instructions inside email bodies (E7).
5. Replace the RF explainer with per-row IF attributions (E6).
6. Test scoring the open window on every event for alerts in under an hour, and schedule monthly offline refits with a held-out recall check.
