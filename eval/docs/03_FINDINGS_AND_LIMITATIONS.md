# 3. Findings, disclosures and limitations

## 3.1 Main findings

1. **The paper reproduces, but some of its claims don't hold on ground truth.** V6 reruns to 99.3% agreement (E0). On real CERT insiders,
   HDBSCAN is the weakest detector: AUC 0.54 on r6.2 and 0.78 pooled over 174 insiders. When it is frozen and applied to new data, it is
   about chance (0.52). The Isolation Forest and V3 carry the signal.
2. **The paper's OR hybrid adds alerts faster than it adds catches.** On r6.2 it doubled alerts for no extra recall. On 174 insiders it added
   recall at 1.8 times the alerts, and a rank-average of the same two scores did better at the same budget (E1, E8).
3. **The app and the paper were different models until Dec 19.** The app computed 8 of 10 features differently, its IF flagged 24% (demo: 84–86%)
   instead of 6%, and its HDBSCAN results depended on which users were in the upload (E0, demo).
4. **Logon features cannot see USB data theft** (CERT scenario 2), the most common insider type in r4.2 and r5.2 (E8). Adding USB events
   and USB features made it visible: 48% of its windows caught at 5%, and 78% of its days at about 57 user-day alerts per day per 1,000 users.
5. **What lifted performance most: personal-baseline features and a better combination.** New features took the IF from AUC 0.73 to 0.86.
   The learned combiner plus the IF/V3 hybrid took it to 0.93. Recall at 5% went from 0.20 for the frozen model to 0.62 (E9).
6. **Grouping alerts per user-day halves the workload.** 57 user-day alerts a day cover 88% of malicious days. Window alerts needed 108 to cover 68% (E9b).
7. **The model can run live.** The architecture was batch only because HDBSCAN was refit for every batch. Fitted offline and applied with
   `approximate_predict`, everything scores within milliseconds as each hour closes, with no recall cost (E9c).
8. **Precision is still low.** Even at the recommended setting, fewer than 1 in 100 alerts is real. Every alert needs a quick triage step:
   explanation, email/file context, analyst review.

## 3.2 Disclosures needed in any paper or report

- **The paper's synthetic labels are invalid.** An index collision in the V4 injection script moved the `is_injected` tags onto other rows.
  Any detection rate measured on them measures nothing (E2a). The injected rows are also inside the paper's 3,366,264-row count and the V6 training data.
- **"2,763 clusters" is a reporting error.** It is the label count of the largest context. The total over all 27 contexts is about 23,700 (E0).
- **The 11.8% hybrid rate is not coverage.** It is the share of windows flagged, and on ground truth most of it is extra alerts (E1).
- **r4.2 and r5.2 were explored before the E9 split.** E8 looked at both releases with other models. The E9 test half was sealed from E9's
  choices and scored once for E9, then once each for E9b and the E9c parity check, with the window model unchanged. Call it a held-out test, not a blind one.
- **The research V5/V6 features look ahead.** They use per-user statistics over the whole period. Only the causal versions (app since Dec 19, E9) are deployable.
- **The frozen release's HDBSCAN was not frozen.** It refit on each release batch, so it is a transductive evaluation, as its own report says.
- **Small samples.** r6.2 has 5 insiders. The E9 test half has 50 (49 with observable activity). Confidence intervals on recall are about ±12 points.

## 3.3 Limitations

- **Synthetic data.** CERT insiders follow a few scripted scenarios. Real insiders and real logs (VPN, cloud, shared accounts) will differ.
- **Training labels cover only scenarios 1–3.** The GBM combiner learned from r4.2. The final score keeps the unsupervised IF/V3 part so that
  other patterns (for example r5.2 scenario 4) are still caught, but performance on attack types outside CERT is unknown.
- **Only logon and USB are scored.** Email, web and file activity are not model inputs. The email stage (E7) is separate and needs hardening.
- **Hourly windows.** An alert arrives within about an hour of the activity. Scoring the open window on every event would be faster, but it is untested.
- **Cold start.** New users have little history for the first weeks. The new-PC feature waits 14 days, and V3 profiles settle after 60 days.
- **Retraining is manual.** Models, rank arrays and thresholds must be rebuilt together, and recall re-checked on held-out data before a swap.
- **The device VM cannot run the models** (no scikit-learn, 3 GB RAM), so the heavy steps ran in the cloud container.
