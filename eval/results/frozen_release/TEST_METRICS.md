# Frozen-model test metrics: CERT r4.2 and r5.2

## Evaluation scope

These metrics are computed only from the frozen r4.2/r5.2 test predictions in this folder. The IF model and scaler were loaded from the r6.2-trained artifacts and were not retrained. HDBSCAN used the app's current per-release inference path, which refits clusters on each release batch; it is not a saved model. No r6.2 training rows or the earlier E8 refit scores are included here.

The positive label is a user-hour window containing at least one malicious logon event from the CERT answer archive. All other observed logon windows are negative. The labels are extremely imbalanced: 165/803,920 (0.0205%) in r4.2 and 580/1,684,947 (0.0344%) in r5.2. Accuracy therefore needs to be read alongside malicious-class precision, recall, F1, PR-AUC, and the confusion counts.

## Confusion counts and thresholded metrics

| Release | Model | TN | FP | FN | TP | Accuracy | Balanced accuracy |
|---|---|---:|---:|---:|---:|---:|---:|
| r4.2 | Frozen IF | 746,171 | 57,584 | 74 | 91 | 92.83% | 73.99% |
| r4.2 | App HDBSCAN | 729,245 | 74,510 | 130 | 35 | 90.72% | 55.97% |
| r5.2 | Frozen IF | 1,528,816 | 155,551 | 271 | 309 | 90.75% | 72.02% |
| r5.2 | App HDBSCAN | 1,538,253 | 146,114 | 416 | 164 | 91.30% | 59.80% |

Per-class metrics:

| Release | Model | Class | Precision | Recall | F1 |
|---|---|---|---:|---:|---:|
| r4.2 | Frozen IF | Normal | 99.990% | 92.836% | 96.280% |
| r4.2 | Frozen IF | Malicious logon window | 0.158% | 55.152% | 0.315% |
| r4.2 | App HDBSCAN | Normal | 99.982% | 90.730% | 95.132% |
| r4.2 | App HDBSCAN | Malicious logon window | 0.047% | 21.212% | 0.094% |
| r5.2 | Frozen IF | Normal | 99.982% | 90.765% | 95.151% |
| r5.2 | Frozen IF | Malicious logon window | 0.198% | 53.276% | 0.395% |
| r5.2 | App HDBSCAN | Normal | 99.973% | 91.325% | 95.454% |
| r5.2 | App HDBSCAN | Malicious logon window | 0.112% | 28.276% | 0.223% |

## Ranking metrics

| Release | Model | ROC-AUC | PR-AUC | Positive prevalence (PR baseline) |
|---|---|---:|---:|---:|
| r4.2 | Frozen IF | 0.9007 | 0.001197 | 0.000205 |
| r4.2 | App HDBSCAN risk | 0.6577 | 0.000346 | 0.000205 |
| r5.2 | Frozen IF | 0.8854 | 0.001740 | 0.000344 |
| r5.2 | App HDBSCAN risk | 0.7396 | 0.000886 | 0.000344 |

## Interpretation

- The frozen IF ranks malicious windows above normal windows well by ROC-AUC, but operational precision is very low because malicious windows are rare. Only 91 of 57,675 r4.2 IF flags and 309 of 155,860 r5.2 IF flags are labeled malicious logon windows.
- The IF finds 55.2% of labeled malicious logon windows in r4.2 and 53.3% in r5.2, while falsely flagging 7.16% and 9.23% of normal windows, respectively.
- HDBSCAN has lower recall (21.2% / 28.3%) and lower PR-AUC than IF in both releases. Its false-positive rates are 9.27% / 8.67%.
- High overall accuracy is misleading here: a detector that predicts every window normal would already exceed 99.96% accuracy. Balanced accuracy and malicious-class metrics better expose the current tradeoff.
- This test target covers malicious logon windows only. It does not establish detection of malicious email, file, HTTP, or device activity outside those windows.
- These are external-release tests for the frozen r6.2 IF artifact, but the releases were previously explored with separately refit models in E8. Disclose that prior exposure in paper methods; do not call the test blind.

## Reproduction artifacts

- `summary.json`: release-level summary.
- `feature_distribution.json`: per-feature test-vs-training scaler comparison.
- `r4.2_row_scores.csv` and `r5.2_row_scores.csv`: one row per scored user-hour window, with label, risk, and flags.
- `eval/scripts/frozen_release_eval.py`: scoring script. IF ranking metrics use `-decision_function` so larger scores mean more anomalous; IF flags use the frozen estimator's `predict()` output.
