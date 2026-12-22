"""Shared pieces for E10: feature groups, the day ranker, and metrics at a fixed alert budget."""
import numpy as np, pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score, average_precision_score

BUDGETS = [1, 2, 5, 10, 20, 50, 100]  # user-day alerts per day per 1,000 users
SEEDS = [1, 2, 3]
G = {
 "logon_usb": ["if_r", "v3_r", "e9_unsup", "logons", "usb", "new_pc", "foreign_pc", "hour_rarity", "weekend_rarity", "usb_rarity", "usb_day_burst",
               "usb_offhours", "n_windows", "off_logons"],
 "history": ["logons_self", "usb_self", "off_logons_self", "usb_trend", "off_logons_trend", "prev7_max_unsup", "prev14_high_days", "history_days"],
 "file": ["files", "files_exe", "files_off", "files_others_pc", "files_self", "files_trend"],
 "email": ["mails", "mails_ext", "mail_new_rcpt", "att_ext", "mb_ext", "max_ext_size", "att_to_own_addr", "mails_own_addr", "mails_others_pc",
           "att_ext_others_pc", "mails_ext_self", "att_ext_self", "mb_ext_self", "att_ext_trend"],
 "web": ["web", "web_domains", "web_new_domains", "web_recent_new_req", "web_max_rarity", "web_rare_domains", "web_rare_req", "web_off",
         "web_self", "web_domains_self", "web_new_domains_self", "web_recent_new_req_self", "web_off_self", "web_recent_new_req_trend"],
 "peer": [f"{c}_peer" for c in ["logons", "usb", "off_logons", "files", "mails_ext", "att_ext", "mb_ext", "web", "web_domains", "web_new_domains",
                                "web_recent_new_req", "web_off"]],
 "sequence": ["seq_usb_rareweb", "seq_usb_extmail", "seq_odd_files", "seq_odd_rareweb", "seq_odd_usb"],
}
ALL = [f for g in G.values() for f in g]
RARE_WEB = ["web_max_rarity", "web_rare_domains", "web_rare_req", "seq_usb_rareweb", "seq_odd_rareweb"]

def weights(d, y):
    """Every incident gets the same total weight; positives together weigh 2% of the negatives."""
    n = d.incident.map(d.incident[y].value_counts()).values
    w = np.ones(len(d)); w[y] = 1.0 / n[y]; w[y] *= 0.02 * (~y).sum() / w[y].sum()
    return w

def fit(d, feats, label="y_any", depth=4, iters=200, lr=0.05, leaf=100, l2=1.0, seeds=SEEDS, neg=0.35):
    """Average of a few gradient-boosted rankers, each on all malicious days and a random share of normal days."""
    y = d[label].values; w = weights(d, y); ms = []
    for s in seeds:
        r = np.random.default_rng(s); k = y | (r.random(len(d)) < neg); ww = np.where(y, w, 1 / neg)
        ms.append(HistGradientBoostingClassifier(max_depth=depth, max_iter=iters, learning_rate=lr, min_samples_leaf=leaf, l2_regularization=l2,
                  max_features=0.5, early_stopping=False, random_state=s).fit(d.loc[k, feats].values.astype(np.float32), y[k], sample_weight=ww[k]))
    return lambda x: np.mean([m.decision_function(x[feats].values.astype(np.float32)) for m in ms], 0)

def pct(s): return pd.Series(s).rank(pct=True).values

def n_alerts(d, b): return int(round(b * d.day.nunique() * d.user.nunique() / 1000))

def flags(d, s, b):
    """The highest-scoring user-days that fit the budget (ties broken at random, so constant scores gain nothing)."""
    k = n_alerts(d, b); o = np.lexsort((np.random.default_rng(0).random(len(s)), -s)); f = np.zeros(len(s), bool); f[o[:k]] = True
    return f

def evaluate(d, s, label="y_any", boot=0, budgets=BUDGETS):
    y = d[label].values; r = {"roc_auc": roc_auc_score(y, s), "pr_auc": average_precision_score(y, s), "malicious_days": int(y.sum()), "user_days": len(d)}
    inc = d.incident.values; F = {b: flags(d, s, b) for b in budgets}
    for b, f in F.items():
        r[f"recall@{b}"] = f[y].mean(); r[f"precision@{b}"] = y[f].mean()
        c = pd.Series(f[y]).groupby(inc[y]).any(); r[f"insiders@{b}"] = f"{int(c.sum())}/{len(c)}"; r[f"insider_recall@{b}"] = c.mean()
        r[f"scenario_recall@{b}"] = {int(k): float(f[y & (d.scenario.values == k)].mean()) for k in sorted(d.scenario[y].dropna().unique())}
    if boot:
        T = boot_table(d, s, y, F)
        for k, v in boot_ci(T, boot).items(): r[k + "_ci95"] = v
    return r

def boot_table(d, s, y, F):
    """Per-user sums, so that user-level resampling is cheap. Flags stay fixed at the full-sample budget cut."""
    t = pd.DataFrame({"u": d.user.values, "y": y.astype(int)})
    for b, f in F.items(): t[f"tp{b}"] = (f & y).astype(int); t[f"f{b}"] = f.astype(int)
    a = t.groupby("u").sum()
    for b, f in F.items(): a[f"c{b}"] = (a[f"tp{b}"] > 0).astype(int)
    a["i"] = (a.y > 0).astype(int); return a

def boot_draws(a, n, seed=2026):
    r = np.random.default_rng(seed); X = a.values.astype(float)
    return pd.DataFrame(np.stack([r.multinomial(len(a), np.full(len(a), 1 / len(a))) @ X for _ in range(n)]), columns=a.columns)

def boot_ci(a, n):
    B = boot_draws(a, n); o = {}
    q = lambda v: [round(float(x), 4) for x in np.nanpercentile(v, [2.5, 97.5])]
    for c in [c for c in a.columns if c.startswith("tp")]:
        b = c[2:]; o[f"recall@{b}"] = q(B[c] / B.y); o[f"precision@{b}"] = q(B[c] / B[f"f{b}"]); o[f"insider_recall@{b}"] = q(B[f"c{b}"] / B.i)
    return o

def load(p):
    d = pd.read_parquet(p).sort_values(["user", "day"]).reset_index(drop=True)
    num = d.select_dtypes("number").columns; d[num] = d[num].astype(np.float32); return d

def line(n, r, bs=(2, 5, 10, 20, 50)):
    return f"{n:34s} AUC {r['roc_auc']:.3f} PR {r['pr_auc']:.3f} | recall " + " ".join(f"@{b}:{r[f'recall@{b}']:.2f}" for b in bs) + " | prec " + " ".join(f"{r[f'precision@{b}']:.3f}" for b in bs) + " | ins " + " ".join(r[f"insiders@{b}"] for b in bs)
