# E9. Improving the model: new features, proper train/validation/test split

Run on Dec 20, 2026. The original project and `eval/results/frozen_release/` were not changed. New files only:
`RESULTS_E9.md`, `scripts/e9_*.py`, `results/e9/`.

## Bottom line

On a sealed test set of 1,000 CERT r5.2 users with 50 insiders, scored once, the improved model catches **3 times more
malicious activity than the frozen release model for the same number of alerts**:

| At a 5% alert budget (sealed test) | Frozen release IF (r6.2) | **E9 model** |
|---|---|---|
| Malicious windows caught (95% CI) | 20% (15–25%) | **62% (50–74%)** |
| Insiders with at least one alert on their malicious activity | 37 of 49 | **49 of 49** |
| Malicious user-days caught | 47% | **68%** |
| Precision (share of alerts that are real) | 0.29% | **0.88%** |
| Alerts per day per 1,000 users | 107 | 108 |
| ROC-AUC (95% CI) | 0.83 (0.80–0.86) | **0.93 (0.91–0.95)** |

At a 10% budget the E9 model catches 78% (68–87%) of malicious windows, compared with 38% for the frozen model.

It is a clear improvement, but **it does not yet meet "nothing slips through"**. About 4 in 10 malicious windows are still missed at 5%,
fewer than 1 in 100 alerts is real, and the weakest case is still USB data theft (scenario 2: 48% caught at 5%).

## Design

**Split by user and by release, with labels kept away from fitting and from the test:**

| Role | Data | Insiders | Windows | Malicious windows |
|---|---|---|---|---|
| Train (fit all detectors; labels used only by the learned combiner) | CERT r4.2, all 1,000 users | 70 | 968,609 | 1,457 |
| Validation (all choices: features, weights, combiner) | r5.2, half of the users | 49 | 1,003,390 | 895 |
| Sealed test (scored once, at the end) | r5.2, the other half | 50 | 1,013,047 | 801 |

The r5.2 users were split in half at random, stratified by insider scenario (`results/e9/e9_split_r52.csv`, seed 2026).
r6.2 could not be used for training here because its USB (device) log is not in the project.

**Windows and labels.** A window is a user-hour with any logon, logoff or USB event. USB-only hours are new: without them, most USB data theft
is invisible. A window is positive when it holds a malicious logon or USB event from the official CERT answers. Email, web and file events
are not observed by this model.

**No look-ahead.** Every feature uses only earlier events. The app's 10 causal features are kept unchanged. The 8 new features are:

| New feature | What it measures |
|---|---|
| `new_pc_logons` | logons to a PC the user has never used before (after a 14-day warm-up) |
| `foreign_pc` | how much the PC belongs to someone else, from earlier logon shares |
| `hour_rarity`, `weekend_rarity` | how unusual this hour or weekend is for this user's own history |
| `usb_connects`, `usb_rarity`, `usb_day_burst`, `usb_offhours` | USB use, how unusual it is for this user, today's USB rate compared with their past daily rate, and USB at unusual hours |

**Architecture kept.** These stages all stay: a global Isolation Forest, HDBSCAN per shift × role with the V6 risk formula, and V3 (KMeans
user profiles per shift plus an IF per cluster). There were three changes. (1) All detectors are fitted once on train and then frozen. HDBSCAN
uses `approximate_predict` instead of refitting on every batch. (2) The OR hybrid is replaced by `max(U, G)`. U is a rank-average of IF and V3
(0.3/0.7). G is a small gradient-boosted combiner trained on r4.2 labels only. It takes the detector ranks plus the features as input, and
gives every insider equal total weight. Taking the max means an alert fires when either part is confident, so U still covers attack types
that never appear in training (r5.2 scenario 4). (3) Alert thresholds are quantiles of the training scores at fixed budgets of 1, 2, 5 and 10%.
They are never chosen from test labels.

## Sealed test, all models (same users, windows and labels)

| Model | ROC-AUC (95% CI) | Recall @2% | Recall @5% (95% CI) | Recall @10% | Insiders caught @5% | Precision @5% |
|---|---|---|---|---|---|---|
| **E9 final: max(learned, IF+V3)** | **0.93 (0.91–0.95)** | **0.41** | **0.62 (0.50–0.74)** | **0.78** | **49/49** | **0.88%** |
| E9 unsupervised IF+V3 only | 0.85 (0.81–0.90) | 0.34 | 0.42 (0.31–0.57) | 0.54 | 48/49 | 0.54% |
| IF, app + new features | 0.86 | 0.15 | 0.33 | 0.50 | 49/49 | 0.41% |
| V3, app + new features | 0.83 | 0.32 | 0.42 | 0.49 | 48/49 | 0.57% |
| IF, app features only | 0.73 | 0.10 | 0.17 | 0.27 | 46/49 | 0.20% |
| Frozen release IF (r6.2) | 0.83 (0.80–0.86) | 0.11 | 0.20 (0.15–0.25) | 0.38 | 37/49 | 0.29% |
| HDBSCAN, frozen, app + new features | 0.52 | 0 | 0 | 0 | 0/49 | – |
| Night rule (22:00–06:00) | 0.34 | 0.07 | 0.12 | 0.14 | 22/49 | 0.12% |
| Random | 0.50 | 0.01 | 0.04 | 0.08 | 20/49 | 0.06% |

Recall by scenario at 5% (E9 final versus frozen IF): scenario 1 (after-hours, USB, leaks) 94% vs 20%; scenario 2 (USB data theft) 48% vs 25%;
scenario 3 (sysadmin logs on as supervisor) 63% vs 19%; scenario 4 (logs on to a colleague's PC) 80% vs 8%.
Only 49 of the 50 test insiders have any malicious logon or USB event.

Validation (used for choices) gave the same ranking with lower numbers: E9 final AUC 0.92, recall 0.46 at 5% and 0.66 at 10%.
The gap between validation and test is sampling variation between two halves of about 50 insiders each. Expect roughly 0.45–0.65 at 5% on new data.

## What this means

1. **New features matter most.** Adding them lifts the plain IF from AUC 0.73 to 0.86. On validation, the USB and other-user-PC features
   were the biggest contributors (IF validation AUC 0.84 with all features, 0.79 without USB, 0.81 without the PC features).
2. **HDBSCAN adds nothing once frozen** (AUC about 0.5), and refitting it on every batch makes results depend on batch size (E0).
   It should not be the app's alert rule. It can stay as a descriptive clustering stage.
3. **V3 plus IF beats either one alone**, and the learned combiner adds the most for scenarios 1–3. It cannot know scenario 4,
   which is why the final score keeps the unsupervised part.
4. **Workload is still the limit.** At 5%, analysts get about 108 window alerts per day per 1,000 users, and about half of all users are flagged
   at some point. Grouping alerts per user-day and adding the email/file/web stages is the next step to cut that.

## Caveats (disclose in any paper)
- r5.2 was explored in E8 with other models before this split was made. The test half was sealed from E9's choices and scored once, but the
  release as a whole was not blind.
- About 20 combiner configurations were compared on validation. There were 50 test insiders, so the CIs are wide (±12 points on recall).
- The learned combiner saw only scenarios 1–3 (r4.2). Results on attack types outside CERT are unknown.
- Using it in the app needs USB/device logs to be ingested, and the combiner's features computed online. Both are additions to the
  current pipeline, not changes to its stages.
- Train and test are synthetic CERT data.

## Rerun
```
python e9_prep.py 4.2 data_labels/cert_r4.2 <LDAP dir> <answers dir> work/r42.parquet   # same for 5.2 -> r52.parquet
python e9_frozen_scores.py <project>/notebooks/models work                              # needs scikit-learn 1.3.2
python e9_train_eval.py fit work            # split, fit detectors on r4.2 (about 7 min on 4 cores)
python e9_cache_scores.py work train|val|test
python e9_experiments.py work               # validation comparisons -> e9_val_experiments.csv
python e9_final_test.py work                # sealed test, refuses to run twice -> e9_test_report.json
```

## E9b. One alert per user-day (workload)

`scripts/e9b_userday.py`. Analysts now get at most one alert per user per day. That alert is the highest E9 window score of the day.
On validation this simple rule did as well as two alternatives: the mean of the top two windows, and a learned day-level model.
The window model is unchanged (it was rebuilt exactly: test window AUC 0.9325, as before). Budgets are user-day alerts per day per
1,000 users, with thresholds set on r4.2 training user-days. A user-day counts as malicious if it holds a malicious logon or USB event.

The rule was chosen on validation. The test half was then scored once more for this step. That is a second look at the test set,
but nothing about the window model changed after the first look.

**Sealed test (49 insiders with observable activity, 312 malicious user-days):**

| Alerts per day per 1,000 users (realized) | E9, one per user-day: malicious days caught (95% CI) | Insiders caught | Precision | Frozen IF, one per user-day: days caught | Insiders caught |
|---|---|---|---|---|---|
| ~2.6 | 22% (14–32%) | 31/49 | 5.2% | 1% | 2/49 |
| ~7 | 34% (24–43%) | 37/49 | 2.9% | 6% | 15/49 |
| ~14 | 39% (29–48%) | 38/49 | 1.7% | 11% | 23/49 |
| ~24 | 52% (41–63%) | 42/49 | 1.3% | 18% | 34/49 |
| **~57** | **88% (80–94%)** | **49/49** | **0.9%** | 29% | 39/49 |
| ~106 | 96% (91–100%) | 49/49 | 0.5% | 47% | 42/49 |

User-day ROC-AUC: E9 0.96 (0.94–0.97), unsupervised IF+V3 0.94, IF with new features 0.92, frozen IF 0.85, night rule 0.55, random 0.59.
At about 57 alerts a day, the median delay from an insider's first malicious day to their first alert is 0 days. 52% of all users get at least one alert over the 17 months.
Recall by scenario at that budget: 1: 100%, 2 (USB theft): 78%, 3: 80%, 4: 89%.

**Compared with window alerts:** at the 5% window budget, analysts got about 108 window alerts per day per 1,000 users, and those covered 68% of malicious user-days.
Grouping per user-day covers 88% with about 57 alerts. That is half the workload and fewer missed days. It does not fix precision:
still about 1 alert in 110 is real, so each alert needs a quick triage step. The email/file stages and the explanations exist for that.

Choosing an operating point: about 57 alerts a day per 1,000 users fits "nothing slips" best (every insider caught, 88% of their days).
About 24 a day is the lighter option (42 of 49 insiders, 52% of days).

## E9c. Live (streaming) scoring

`scripts/e9c_stream.py` replays all 2.6 million r5.2 logon and USB events one at a time, in time order. It scores the
1,000 test users with the frozen bundle (`models/e9_release/`). Nothing is refit while streaming. `scripts/e9c_parity.py` then
compares the streaming scores with the batch scores of the same windows.

**How it works live**
- Each event updates small per-user and per-PC state. That state holds the last 20 windows, an hour-of-day histogram, weekend and USB
  counts, daily USB totals, the PCs each user has used, and logon counts per PC. All of it comes from past events only.
- A user-hour window closes at the top of the next hour. All windows that close in the same hour are scored together.
- IF, V3, the GBM and the rank lookups are fast. HDBSCAN is not refit: each window is placed in the offline clusters with
  `approximate_predict`. That is why batching was needed before: refitting HDBSCAN is slow, but predicting with a fitted one is cheap.
- A user-day alert fires the first time a window that day goes over the threshold, at most once per user per day.

**Speed (one Python process on one core of a 4-core cloud machine):**

| Step | Time |
|---|---|
| Updating state per event | 7.4 µs |
| Building features per closed window | 18 µs |
| Scoring an hour's closed windows (median 18 windows, up to 628) | median 45 ms, 95th percentile 82 ms, max 224 ms |
| Scoring one window on its own (worst case) | 23 ms (mostly fixed per-call cost of the models) |
| Throughput when batched | about 1,760 windows per second |

So an alert is ready within a fraction of a second after its hour closes. The hour itself is the main delay: an alert comes at most
about an hour after the activity started. For 1,000 users the load is tiny. A 100,000-user organization would score at most about
60,000 windows per hour boundary, about 35 seconds on one core. That load can be split across cores by user.

**Streaming matches batch (sealed test half, 1,013,047 windows):**
- 99.3% of window scores are identical to batch (99.9% after each user's first 60 days). Correlation 0.999. Window ROC-AUC 0.9323 streaming against 0.9325 batch.
- The only systematic difference: V3 places a user in a profile cluster from their first 60 days. Live, the profile so far is used
  until those 60 days have passed. The batch version used the full 60 days from the start, which is a small look-ahead.
- User-day recall is the same at every budget, for example 87.5% of malicious days and 49 of 49 insiders at about 57 alerts a day.
  Live gives 0.7% more alerts (57.2 against 56.8 per day per 1,000 users).
- So going live costs no recall. (This check reuses the test labels only to compare two scorings of the same already-chosen model.)

**What runs live and what stays periodic**

| Live, per event or per hour | Periodic, offline (for example monthly) |
|---|---|
| Event state updates and all 18 features | Refitting HDBSCAN contexts (about 3 minutes on a 40k-window sample per context set) |
| IF, V3 and GBM scoring; HDBSCAN `approximate_predict` | Refitting the IF, V3 KMeans and per-cluster IFs, and the GBM |
| Rank lookups, user-day alert rule | Rebuilding the rank arrays and thresholds (`e9c_freeze.py`) and re-checking recall |

Not yet tested: scoring the open window on every event for instant alerts, before the hour ends. It would cost about 23 ms per event.
Partial-hour windows would need their own check of recall and false alarms.
