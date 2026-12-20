import numpy as np, pandas as pd
from sklearn.metrics import roc_auc_score, average_precision_score
BUDGETS = [0.005, 0.01, 0.02, 0.05, 0.0635, 0.118]
def window_metrics(y, s, name):
    y = np.asarray(y, bool); s = np.asarray(s, float)
    out = {"detector": name, "positives": int(y.sum()), "roc_auc": round(roc_auc_score(y, s), 4),
           "pr_auc": round(average_precision_score(y, s), 6), "base_rate": round(y.mean(), 8)}
    order = np.argsort(-s, kind="stable"); n = len(s)
    # rank of each positive (ties broken pessimistically by stable order)
    ranks = np.empty(n, int); ranks[order] = np.arange(1, n + 1)
    for b in BUDGETS:
        k = int(round(b * n)); out[f"recall@{b*100:g}%"] = round(float((ranks[y] <= k).mean()), 4)
    out["median_rank_pct_of_positives"] = round(100 * float(np.median(ranks[y])) / n, 2)
    return out
def flag_metrics(y, f, name):
    y = np.asarray(y, bool); f = np.asarray(f, bool)
    return {"detector": name, "flag_rate_pct": round(100 * f.mean(), 3), "recall": round(float(f[y].mean()), 4),
            "fpr": round(float(f[~y].mean()), 4), "precision": round(float(y[f].mean()), 8),
            "lift": round(float(f[y].mean() / max(f[~y].mean(), 1e-12)), 3)}
