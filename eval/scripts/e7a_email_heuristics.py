"""E7a: evaluate the email pipeline's deterministic stages (heuristic filter and policy parsing)
on all 39,282 emails in data/email_dataset_from_logs_2026_06_12.csv plus the 13 demo emails.
Labels: the dataset is built from 8 body templates; the 4 data-request templates are the
policy-relevant ones (customer export, supplier pricing, repository archive, archived design specs)."""
import sys, importlib.util, json, types
import numpy as np, pandas as pd
U = "/mnt/user-data/uploads/BehaviorGaurd-AI"; R = "/tmp/claude-0/eval/results"
# load the pipeline module without its LLM/DB imports
src = open(f"{U}/app/services/email_pipeline.py").read()
for m in ["langchain_openai", "app.api.db", "psycopg2", "psycopg2.extras"]:
    sys.modules.setdefault(m, types.ModuleType(m))
sys.modules["langchain_openai"].ChatOpenAI = object
sys.modules["app.api.db"].get_cursor = lambda *a, **k: None
ns = {"__name__": "email_pipeline"}
exec(compile(src, "email_pipeline.py", "exec"), ns)
e = pd.read_csv(f"{U}/data/email_dataset_from_logs_2026_06_12.csv")
SUSP = ["Please include archived design specifications and previous versions.",
        "Could you send historical supplier pricing documentation?",
        "Can you share the complete customer export for historical analysis?",
        "I may need the full repository archive for future reference."]
e["y"] = e["content"].isin(SUSP)
e["external_recipient"] = e["recipient_to"].fillna("").apply(lambda s: any(not x.strip().lower().endswith("@dtaa.com") for x in str(s).split(";") if x.strip()))
kept, _ = ns["filter_interesting_emails"](e)
e["passes"] = e.index.isin(kept.index)
kw = e["content"].str.lower().str.contains("|".join(["customer", "export", "database", "pricing", "confidential", "repository", "archive", "source code", "supplier", "design", "document", "records", "historical", "transfer", "backup"]))
res = {"emails": int(len(e)), "policy_relevant": int(e.y.sum()), "external_share_pct": round(100 * e.external_recipient.mean(), 2),
       "pass_rate_pct": round(100 * e.passes.mean(), 2), "recall": round(e.passes[e.y].mean(), 4),
       "precision": round(e.y[e.passes].mean(), 4), "benign_passing": int((e.passes & ~e.y).sum()),
       "keyword_hit_rate_benign_pct": round(100 * kw[~e.y].mean(), 2)}
by_t = e.groupby("content").agg(n=("y", "size"), relevant=("y", "first"), pass_rate=("passes", "mean"),
                                 keyword=("content", lambda c: c.str.lower().str.contains("customer|export|database|pricing|confidential|repository|archive|source code|supplier|design|document|records|historical|transfer|backup").mean())).reset_index()
# threshold sweep on the same scoring rule
sc = e.attachment_count.gt(0).astype(int) + 2 * e.external_recipient.astype(int) + 3 * kw.astype(int)
sweep = [{"cut": c, "pass_rate_pct": round(100 * (sc >= c).mean(), 2), "recall": round((sc >= c)[e.y].mean(), 4),
          "precision": round(e.y[sc >= c].mean(), 4)} for c in [1, 2, 3, 4, 5, 6]]
pol = ns["parse_policy_file"](f"{U}/data/dtaa_security_privacy_policy.md")
res["policy_sections_parsed"] = list(pol.keys()); res["policy_section_lengths"] = {k: len(v) for k, v in pol.items()}
# demo emails
d = pd.read_csv(f"{U}/data/dataset3_emails_2026-06-20.csv")
d["external_recipient"] = d["recipient_to"].fillna("").apply(lambda s: any(not x.strip().lower().endswith("@dtaa.com") for x in str(s).split(";") if x.strip()))
dk, _ = ns["filter_interesting_emails"](d)
d["passes"] = d.index.isin(dk.index)
d[["employee_id", "subject", "recipient_to", "attachment_count", "external_recipient", "passes"]].to_csv(f"{R}/e7a_demo_emails_filter.csv", index=False)
json.dump(res, open(f"{R}/e7a_filter_summary.json", "w"), indent=2)
by_t.to_csv(f"{R}/e7a_by_template.csv", index=False); pd.DataFrame(sweep).to_csv(f"{R}/e7a_cut_sweep.csv", index=False)
print(json.dumps({k: v for k, v in res.items() if k != "policy_section_lengths"}, indent=1)); print(by_t.to_string()); print(pd.DataFrame(sweep).to_string())
print(d[["employee_id", "subject", "external_recipient", "attachment_count", "passes"]].to_string())
