# E10. More data types and a daily second-stage ranker

Run on December 22, 2026. New files only: `RESULTS_E10.md`, `scripts/e10_*.py`, `scripts/make_e10_charts.py`, `results/e10/`, `models/e10_release/`.

## Bottom line

On 1,000 held-out r5.2 users, at 5 alerts a day per 1,000 users, E10 catches **68% (55–78%)** of malicious user-days. E9 catches 16% (11–23%). The paired difference is 52 points (95% CI 37 to 64). The share of alerts that are real rises from 4.0% to **17.0%**.

It is still far from "few false alarms": about 5 of every 6 alerts are false at that budget. Where insiders are rarer, precision is much lower (test B). The data is synthetic, and part of the gain may not carry over to real logs (see Caveats).

## What changed

- **New logs.** The CERT file, email and web logs of r4.1, r4.2, r5.1, r5.2 and r6.2 were downloaded from KiltHub and checked against the publisher's MD5 sums. Only metadata is used. Page, file and email text is never read.
- **Unit.** One row per user-day, which is also the alert unit. A day is malicious if it holds any malicious event of any type.
- **Features.** 73 per day: E9 detector scores and logon/USB totals, personal history and 7-day trends, file copies to USB, email (external recipients, attachments, mail to one's own private address), web (sites new to the user, sites rare in the organization), peer-group comparison by role, and short sequences such as USB use followed by external mail.
- **No look-ahead.** Baselines use earlier days only. Peer features compare with the same day. A score is ready when the day closes, so E10 is a daily ranker, not an hourly one.
- **Model.** Gradient-boosted trees (average of 3), each insider case given equal total weight. The final score is the higher of the ranker's percentile and the E9 unsupervised percentile.

## Protocol

| Test | Train | Choices made on | Tested on |
|---|---|---|---|
| A. New company, held-out users | r4.2 | r5.2 half A | r5.2 half B |
| B. Releases not used to build E9 or E10 | r4.2 + r5.2 | same | r4.1, r5.1, r6.2 |
| C. Known company, new users | 4 of 5 user folds | same, fixed in every fold | the remaining fold |

Every model gets the same number of alerts: the top user-days that fit the budget over the test period. Confidence intervals come from 2,000 resamples of users, with the alert cut held fixed.

## Test A: held-out r5.2 users

649 malicious days, 51 insider cases (50 insiders, plus one case whose victim's account falls in this half).

| Alerts per day per 1,000 users | Malicious days caught: E10 (95% CI) | E9 | V6 | Alerts that are real: E10 (95% CI) | E9 | V6 | Insider cases caught: E10 | E9 | V6 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | **38% (28–48%)** | 9% | 0% | **48.2% (34.2–60.9%)** | 11.2% | 0.2% | **39/51** | 26/51 | 1/51 |
| 2 | **55% (44–65%)** | 10% | 0% | **34.8% (24.3–45.6%)** | 6.6% | 0.2% | **43/51** | 31/51 | 1/51 |
| 5 | **68% (55–78%)** | 16% | 1% | **17.0% (11.0–24.1%)** | 4.0% | 0.2% | **44/51** | 37/51 | 3/51 |
| 10 | **76% (65–85%)** | 19% | 4% | **9.5% (6.1–13.6%)** | 2.4% | 0.5% | **48/51** | 39/51 | 15/51 |
| 20 | **82% (73–89%)** | 25% | 9% | **5.1% (3.3–7.3%)** | 1.6% | 0.6% | **49/51** | 42/51 | 31/51 |
| 50 | **93% (89–97%)** | 50% | 34% | **2.3% (1.6–3.2%)** | 1.3% | 0.9% | **51/51** | 51/51 | 37/51 |
| 100 | **99% (97–100%)** | 83% | 66% | **1.2% (0.8–1.7%)** | 1.0% | 0.8% | **51/51** | 51/51 | 43/51 |

ROC-AUC: E10 0.982, E9 0.912, V6 0.876. PR-AUC: E10 0.349, E9 0.045, V6 0.008.

E9 and V6 cannot see days with only web or email activity. Counting only the 312 days with malicious logon or USB events is a fairer comparison for them:

| Alerts per day per 1,000 users | Malicious days caught: E10 (95% CI) | E9 | V6 | Alerts that are real: E10 (95% CI) | E9 | V6 | Insider cases caught: E10 | E9 | V6 |
|---|---|---|---|---|---|---|---|---|---|
| 2 | **38% (26–51%)** | 21% | 0% | **11.3% (7.9–15.1%)** | 6.2% | 0.0% | **40/50** | 30/50 | 0/50 |
| 5 | **50% (37–66%)** | 30% | 1% | **6.0% (4.2–8.2%)** | 3.7% | 0.1% | **43/50** | 36/50 | 2/50 |
| 10 | **59% (47–73%)** | 37% | 6% | **3.6% (2.5–4.9%)** | 2.2% | 0.4% | **47/50** | 37/50 | 14/50 |
| 20 | **68% (57–80%)** | 44% | 12% | **2.0% (1.4–2.8%)** | 1.3% | 0.4% | **48/50** | 41/50 | 26/50 |
| 50 | **88% (82–94%)** | 80% | 27% | **1.1% (0.8–1.4%)** | 1.0% | 0.3% | **50/50** | 49/50 | 36/50 |

**Thresholds transfer, with some drift.** Actual alert volume lands up to about 30% above the target when setting the threshold on the validation users' unlabeled scores and applying it unchanged to the test users (ranker score only, without the unsupervised part):

| Target alerts/day per 1,000 | Actual | Days caught | Alerts that are real |
|---|---|---|---|
| 2 | 2.6 | 65% | 31.7% |
| 5 | 6.5 | 73% | 14.0% |
| 10 | 12.5 | 78% | 7.8% |
| 20 | 24.1 | 84% | 4.4% |
| 50 | 54.4 | 91% | 2.1% |

## Test B: three more releases

| Release (insiders) | Days caught @5: E10 | E9 | @10: E10 | E9 | @50: E10 | E9 | Insiders caught @10: E10 | E9 |
|---|---|---|---|---|---|---|---|---|
| r4.1 (3) | 94% | 16% | 97% | 25% | 100% | 50% | 3/3 | 3/3 |
| r5.1 (4) | 79% | 24% | 84% | 28% | 90% | 64% | 4/4 | 4/4 |
| r6.2 (5) | 63% | 9% | 65% | 13% | 77% | 41% | 5/5 | 3/5 |
| **Pooled (12)** | **74%** | 15% | **78%** | 20% | **86%** | 51% | **12/12** | 10/12 |

Training on r4.2 only gives 73% at 10 alerts a day. With 12 insiders and 168 malicious days, treat these as a sanity check, not a precise estimate. r4.1 and r5.1 had not been used in this project before. r6.2 had: V6 was trained on it and E1/E8 measured on it.

## Test C: 5-fold cross-validation

169 insider cases. At 10 alerts a day E10 catches 96% (94–98%) of malicious days and 169/169 cases, E9 30% (26–34%) and 150/169. The E9 combiner was trained on r4.2, which favors E9 here. This test is optimistic: other insiders from the same companies are in the training folds.

## What drives the gain

All choices were made on the r5.2 validation half. The selection score is the mean recall at 2, 5, 10 and 20 alerts a day.

| Stage | Option | Recall @2 | @5 | @10 | @20 | Precision @5 | Selection score |
|---|---|---|---|---|---|---|---|
| reference | E9 final (window max) | 14% | 19% | 21% | 29% | 4.7% | 0.206 |
| reference | E9 unsupervised | 12% | 17% | 19% | 29% | 4.3% | 0.190 |
| features | +logon_usb | 5% | 10% | 18% | 38% | 2.7% | 0.179 |
| features | +history | 7% | 20% | 38% | 60% | 5.2% | 0.314 |
| features | +file | 9% | 26% | 39% | 65% | 6.7% | 0.347 |
| features | +email | 10% | 23% | 43% | 68% | 5.8% | 0.358 |
| features | +web | 68% | 73% | 75% | 77% | 18.6% | 0.731 |
| features | +peer | 69% | 73% | 75% | 77% | 18.7% | 0.736 |
| features | +sequence | 69% | 73% | 75% | 78% | 18.7% | 0.739 |
| features | all minus rare web domains | 70% | 74% | 75% | 77% | 18.8% | 0.739 |
| size | d2_i200 | 64% | 71% | 76% | 80% | 18.2% | 0.729 |
| size | d3_i200 | 67% | 74% | 75% | 79% | 18.8% | 0.738 |
| size | d4_i200 | 69% | 73% | 75% | 78% | 18.7% | 0.739 |
| size | d4_i100 | 68% | 73% | 76% | 81% | 18.7% | 0.745 |
| size | d4_i400 | 69% | 73% | 74% | 76% | 18.5% | 0.729 |
| size | d6_i200 | 69% | 73% | 74% | 77% | 18.5% | 0.732 |
| size | d3_i200_leaf400_l2_10 | 63% | 72% | 76% | 78% | 18.4% | 0.723 |
| fusion | ranker only | 68% | 73% | 76% | 81% | 18.7% | 0.745 |
| fusion | max(ranker, E9 unsupervised) | 63% | 78% | 84% | 87% | 19.8% | 0.780 |
| fusion | 0.95 ranker + 0.05 unsupervised | 41% | 71% | 77% | 81% | 18.1% | 0.677 |
| fusion | 0.80 ranker + 0.20 unsupervised | 20% | 36% | 62% | 81% | 9.1% | 0.497 |

- **Web data matters most.** With only logon, USB and history features, the test result falls to 18% at 5 alerts a day, close to E9.
- **Peer-group and sequence features add almost nothing** once web data is in. They were expected to help more.
- **The unsupervised part is needed for unfamiliar attacks.** On validation it lifted scenario 4 from 13% to 46% at 10 alerts a day, at the cost of some precision at the smallest budget.
- **Also tried and not adopted:** ranking every feature within its organization and day (no gain), and a separate Isolation Forest on the daily features (helped scenario 4, hurt the smallest budgets).

## Exact false alarms (test A)

345,856 user-days, 649 malicious.

| Alerts per day per 1,000 users | Alerts raised | Real | False | **False-alarm share, E10** | E9 | Normal user-days wrongly flagged, E10 |
|---|---|---|---|---|---|---|
| 1 | 517 | 249 | 268 | **51.84%** | 88.78% | 0.08% |
| 2 | 1,034 | 360 | 674 | **65.18%** | 93.42% | 0.20% |
| 5 | 2,585 | 440 | 2,145 | **82.98%** | 95.98% | 0.62% |
| 10 | 5,170 | 491 | 4,679 | **90.50%** | 97.58% | 1.36% |
| 20 | 10,340 | 531 | 9,809 | **94.86%** | 98.40% | 2.84% |
| 50 | 25,850 | 605 | 25,245 | **97.66%** | 98.74% | 7.31% |

Pooled over r4.1, r5.1 and r6.2 (test B): E10 96.92% at 1 a day, 98.39% at 2, 99.31% at 5, 99.64% at 10. E9: 99.72%, 99.74%, 99.86%, 99.91%.

## In the app

`app/services/e10_scorer.py` runs E10 on uploads and live events. It differs from the evaluation above in three ways, so it was measured again (`e10_app_eval.py`, `results/e10/e10_app_report.json`):

- It uses the app's E9 build (scikit-learn 1.3.2), and the ranker was trained on that build's scores. Ranked the same way as test A, it gives the same result: 68% of days caught and 17.0% precision at 5 a day.
- Ranks are taken against frozen reference days, not the test period.
- The alert line is fixed in advance, so the real alert volume moves around the target.

| Budget setting | Held-out r5.2 users: alerts/day | Days caught (95% CI) | False-alarm share | Cases | r4.1, r5.1, r6.2: alerts/day | Days caught | False-alarm share | Insiders |
|---|---|---|---|---|---|---|---|---|
| 1 | 1.2 | 39% (29–48%) | 58.4% | 39/51 | 0.6 | 23% | 98.2% | 10/12 |
| 2 | 2.7 | 60% (48–70%) | 72.1% | 43/51 | 1.1 | 46% | 98.1% | 11/12 |
| 5 | 6.6 | 71% (59–81%) | 86.5% | 46/51 | 3.0 | 66% | 99.0% | 12/12 |
| 10 | 12.8 | 78% (68–87%) | 92.3% | 48/51 | 7.9 | 77% | 99.5% | 12/12 |
| 20 | 24.0 | 84% (74–91%) | 95.6% | 49/51 | 17.2 | 80% | 99.8% | 12/12 |
| 50 | 54.2 | 94% (89–97%) | 97.8% | 51/51 | 47.9 | 86% | 99.9% | 12/12 |

Left: trained on r4.2, references and lines from r5.2 half A. Right: the shipped model, trained on r4.2 + r5.2 with lines from out-of-fold scores.

## Checks

- **Recount.** `e10_verify.py` rebuilds the labels from the CERT answer files and recounts test A. `e10_verify_more.py` recounts 400 numbers from tests A, B and C for E10, E9 and V6 with separate code. All matched.
- **No look-ahead.** `e10_lookahead_test.py` cuts every r4.2 log at October 1, 2010, rebuilds the 189,237 earlier user-days and gets identical features. One exception comes from E9: V3 picks a user's peer group from their first 60 days, including days after the one being scored. No malicious day in test A falls in that period, and leaving those days out changes recall at 5 a day from 67.8% to 67.5%. The app uses past days only.
- **App parity.** `e10_app_parity.py` feeds 7.9 M raw r4.2 events (January 2 to April 25, 2010) through the app scorer, with calls that stop mid-day and a restart from saved state. 69 of 71 compared features are identical. The other two (`v3_r`, `e9_unsup`) differ on about 3% of days because of the peer-group point above. Alert decisions agree on 99.96% of 80,135 user-days.

## Caveats

- **The r5.2 test half is not fresh.** It was scored for E9, E9b and E9c before. No E10 choice used it, but call it held-out, not blind.
- **Precision depends on how common insiders are.** About 5% of r5.2 users are insiders, far more than in a real company. In test B it is 12 of 7,000 users, and precision at 10 alerts a day falls to 0.4% (E9 0.1%). At 1 alert a day it is 3.1%, with 12/12 insiders still caught.
- **Knowledge of the scenarios shaped the features.** We knew how CERT insiders behave when choosing which signals to build.
- **Synthetic giveaways.** In r4.2 and r5.2 only insiders visit wikileaks.org and the keylogger sites. In r5.2 only scenario 4 insiders send mail from a colleague's PC. Without the rare-site features, test A is unchanged (68% at 5 alerts a day). The mail signal is absent from r4.2, so it cannot help test A, but it explains why scenario 4 reaches 100% in cross-validation.
- **Browsing in CERT is regular.** Users rarely visit new sites, so a burst of job sites stands out more than it would in real traffic.
- **Unseen attacks remain hard.** In test A, scenario 4 is caught on 10% of its days at 5 alerts a day and 26% at 10.
- **Privacy.** Web and email metadata are more intrusive than logon logs. A real deployment needs a legal basis and employee notice.

## Rerun

```
# raw/<release>/ holds http, email, file, logon and device logs without the id and content columns (zstd), plus LDAP/
python e9_prep.py 5.2 <logon+device dir> <LDAP dir> <answers dir> work/r52.parquet      # same for 4.2, 4.1, 5.1, 6.2
python e10_e9scores.py e9_release.joblib work/r52.parquet work/s52.parquet
python e10_reduce_logs.py raw/r5.2 logs/r52
python e10_features.py 5.2 work/r52.parquet work/s52.parquet logs/r52 "<logon csv glob>" <LDAP dir> <answers dir> work/d52.parquet
python e10_select.py work            # choices, validation only
python e10_final_test.py work AC     # tests A and C, refuses a second run
python e10_final_test.py work B      # test B, refuses a second run
python e10_v6_baseline.py <app model dir> work 42 52 41 51 62    # scikit-learn 1.3.2
python e10_v6_eval.py work 42 52 41 51 62
python e10_freeze.py work e10_release
python make_e10_charts.py results/e10 ../docs/images/charts
# app version: score the windows with the app's E9 bundle (scikit-learn 1.3.2) into work/a??.parquet, then
python e10_app_eval.py work <app>/notebooks/models/e10_release
python e10_app_parity.py <app dir> raw/r4.2 work 2010-04-25
python e10_verify.py work <answers dir> && python e10_verify_more.py work
```
