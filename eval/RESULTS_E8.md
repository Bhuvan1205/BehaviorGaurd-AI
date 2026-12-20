# E8. More real insiders: CERT r4.2 and r5.2 (174 insiders in total)

Run on Dec 19, 2026. The original project and all earlier results were not changed. New files only:
`RESULTS_E8.md`, `data_labels/`, `scripts/e8_*.py`, `results/e8_*`.

## Why

E1 tested on CERT r6.2, which has only 5 insiders (18 malicious logon windows). That is too few to say much.
CERT r4.2 and r5.2 are the releases built with many insiders: 70 and 99. Their ground truth is in the same
official answers file. Data sources and checksums: `data_labels/MANIFEST.md`.

## Method (`scripts/e8_more_insiders.py`, `scripts/e8_pooled.py`)

For each release, from its raw `logon.csv`: one row per user-hour with any logon or logoff
(the same windows as V6; on r6.2 this gives exactly 3,366,264 rows). The 10 research features are rebuilt
with `features_v5.py`, role groups come from LDAP with the V5 notebook mapping, and then, from scratch and without labels:
the V6 recipe (HDBSCAN per shift × role group, min 50/10; global IF, 200 trees, contamination 0.06),
the V3 recipe (the project's own `notebooks/v4_pipeline.py`, read only), and the same rules as E1.

Labels from the answers file, four levels:
- **Logon window**: a window holding a malicious logon/logoff event (as in E1).
- **Any-activity window**: a window holding any malicious event (logon, USB, file, email, web). This adds the file/email/web/USB labels.
- **User-day**: a day with any malicious event (day score = max window score).
- **User**: the insider, over the whole period.

Sanity check: the same rebuilt pipeline on r6.2 matches E1 (IF ROC-AUC 0.91 vs 0.88, V3 0.93 vs 0.92, HDBSCAN 0.62 vs 0.54).
Its HDBSCAN noise rate is 5.2% instead of the stored 6.35%, because the rebuild is close to the V6 features but not identical.

| Release | Users | Windows | Insiders | Malicious logon windows | Any-activity windows | Malicious user-days |
|---|---|---|---|---|---|---|
| r4.2 | 1,000 | 803,920 | 70 | 165 | 807 | 986 |
| r5.2 | 2,000 | 1,684,947 | 99 | 580 | 1,220 | 1,307 |
| r6.2 | 4,000 | 3,366,264 | 5 | 18 | 62 | 78 |
| **Pooled** | 7,000 | 5,855,131 | **174** | **763** | **2,089** | **2,371** |

That is 42 times more malicious logon windows than E1.

## Headline results (pooled; scores are ranked within each release first)

Logon windows (763 positives):

| Detector | ROC-AUC | Recall @2% | Recall @6.35% | Recall @11.8% | Median rank of positives |
|---|---|---|---|---|---|
| Random | 0.51 | 0.02 | 0.06 | 0.11 | 49% |
| HDBSCAN risk (paper) | 0.78 | 0.14 | 0.39 | 0.60 | 10.6% |
| Isolation Forest (paper) | 0.89 | 0.25 | 0.39 | 0.66 | 9.4% |
| Hybrid OR flag (paper) | 0.90 | 0.25 | 0.40 | 0.64 | 7.0% |
| Hybrid rank-average | 0.92 | 0.36 | 0.66 | 0.73 | 4.1% |
| **V3 KMeans + per-cluster IF** | **0.93** | **0.56** | **0.75** | **0.85** | **1.5%** |
| Rule: max(z_logon, z_pcs) | 0.63 | 0.25 | 0.26 | 0.26 | 25.7% |
| Rule: night activity | 0.58 | 0.15 | 0.37 | 0.41 | 33.6% |
| Rule: new or someone else's PC | 0.83 | 0.04 | 0.59 | 0.75 | 5.3% |

Flags as the paper uses them:

| Flag | Flag rate | Recall (logon windows) | Lift | Recall (any-activity windows) |
|---|---|---|---|---|
| HDBSCAN | 5.3% | 0.39 | 7.3 | 0.21 |
| IF | 6.0% | 0.37 | 6.2 | 0.19 |
| OR (paper Table 1) | 10.7% | 0.61 | 5.7 | 0.33 |
| V3 calibrated | 0.96% | 0.42 | **44.3** | 0.16 |

Any-activity windows (2,089): every detector drops (ROC-AUC 0.64 to 0.77, V3 best). User-days (2,371): 0.59 to 0.72, V3 best.

## What changes compared with E1

1. **HDBSCAN is better than chance on real insiders, but still the weakest model.** With 174 insiders its ROC-AUC is 0.78
   (E1 said 0.54 on 5 insiders, too few to judge). It is below the IF (0.89) and V3 (0.93) in every release.
2. **The paper's OR flag does add recall here** (0.61 against 0.37 for the IF alone), unlike on r6.2. But it pays for it with
   1.8 times the alerts, and at the same 11.8% budget the OR (0.64) is beaten by a rank-average of the same two scores (0.73)
   and by V3 (0.85). So the paper's choice of hybrid is still not the best way to combine them.
3. **V3 (the older model) is still the best detector overall** and the only one with high precision (lift 44 at a 1% flag rate).
4. **What the logon features can and cannot see depends on the scenario:**

| Scenario (CERT) | What the insider does | Best detector, logon windows (ROC-AUC) | Insiders in top 5% of users (best user score) |
|---|---|---|---|
| 1 | After-hours logons, USB, leaks to wikileaks | Night rule 0.95 to 0.97; V3 0.88 to 0.90; IF 0.86 to 0.88 | r4.2: 10 of 30, r5.2: 6 of 29 (HDBSCAN flag rate) |
| 2 | Job hunting, then steals data on USB | No logon signal at all (no malicious logons) | 1 to 4 of 30, about chance |
| 3 | Sysadmin plants a keylogger, logs on as the supervisor | IF 0.91 to 0.97 | **10 of 10 in both releases** (IF / OR flag rate) |
| 4 (r5.2) | Logs on to a colleague's PC, emails files out | V3 0.97, hybrid 0.95, IF 0.90 | 9 of 30 (max z rule), V3 4 of 30 |

5. **The app's email gate** (top 5% of users by OR flag rate) would pick 12 of 70 insiders in r4.2 and 14 of 99 in r5.2
   (chance: about 3.5 and 5). It catches the scenario 3 sysadmins and some after-hours users, and misses almost all
   data-theft insiders (scenario 2), which logon features cannot see.

## Caveats
- Models are retrained per release on that release's data, without labels (unsupervised, as in the paper). The saved V6 models are not used.
- r4.2 and r5.2 have roles not in the V5 mapping (for example AssemblySupervisor, trainers): 11 and 4 users go to "other", as the V5 notebook does.
- Scenario 2 has no malicious logon events, so its windows count only in the any-activity, day and user levels.

## Files
- `results/e8_<release>_window_level.csv` (per label and scenario), `_flag_level.csv`, `_day_level.csv`, `_user_level.csv` (per scenario),
  `_label_coverage.csv` (how many malicious events of each type fall inside a logon window), `_summary.json`, `_malicious_events.csv`.
- `results/e8_pooled_*.csv` and `results/e8_*.log`.
- Rerun: `python e8_more_insiders.py 4.2 data_dir answers_dir notebooks/v4_pipeline.py results/` (about 1 minute for r4.2,
  3 minutes for r5.2, 8 minutes for r6.2 on 4 cores), then `python e8_pooled.py <dir with work_e8_*.parquet> results/`.
