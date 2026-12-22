"""Regression check: verdicts only, on the 123 older E7 cases (same sampling and seeds as eval/scripts/e7b_llm_verdicts.py).
Usage: python run_e7_cases.py <project folder> <version> [<version> ...]"""
import collections, json, os, pathlib, random, re, sys
os.environ["LANGCHAIN_OPENAI_TCP_KEEPALIVE"] = "0"
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
import budget, run_eval as R

root = pathlib.Path(sys.argv[1])
src = next(p for p in (root / "eval/scripts/e7b_llm_verdicts.py", R.HERE.parent / "scripts/e7b_llm_verdicts.py") if p.exists()).read_text()
app = R.load_app(root)


def external(s):
    return any(not x.strip().lower().endswith("@dtaa.com") for x in str(s).split(";") if x.strip())


def cases():
    """Run only the case-building part of the original script, keeping the two fields it dropped."""
    body = src[src.index("random.seed(11)"):src.index("def run(c):")]
    body = re.sub(r"def ctx\(rows\):.*", 'def ctx(rows): return [{"email_date": str(r.email_date), "subject": r.subject, "recipient_to": r.recipient_to, "content": r.content,'
                  ' "attachment_count": int(getattr(r, "attachment_count", 0)), "external_recipient": external(r.recipient_to)} for r in rows.itertuples()]', body)
    ns = {"random": random, "pd": pd, "ep": app, "U": str(root), "external": external}
    exec(body, ns)
    for c in ns["cases"]:
        for e in c["emails"]:
            e.setdefault("attachment_count", 0); e.setdefault("external_recipient", external(e["recipient_to"]))
    return ns["cases"]


def verdict(c, v, llm, sections, subs, titles):
    full = [{k: e[k] for k in ("email_date", "subject", "recipient_to", "content")} for e in c["emails"]]
    fake = type("A", (), {"filter_interesting_emails": staticmethod(lambda df: (df, full)), "select_policy_sections": staticmethod(app.select_policy_sections),
                          "analyze_emails_with_policy": staticmethod(app.analyze_emails_with_policy), "SYSTEM_PROMPT": app.SYSTEM_PROMPT})
    out = R.audit({"emails": c["emails"]}, R.VERSIONS[v], fake, llm, sections, subs, titles)
    return {"case": c["case"], "group": c["group"], "verdict": "ERROR" if out["error"] else out["verdict"], "explanation": out["explanation"]}


if __name__ == "__main__":
    from langchain_openai import ChatOpenAI
    sections, subs, titles = app.parse_policy_file(R.policy_path(root)), R.subsections(root), R.section_titles(root)
    todo = cases()
    for v in sys.argv[2:]:
        llm = ChatOpenAI(api_key=R.api_key(root), model_kwargs={"response_format": {"type": "json_object"}}, max_retries=8,
                         http_client=budget.sync_client(f"{v}_e7"), **R.VERSIONS[v]["llm"])
        with ThreadPoolExecutor(12) as ex:
            rows = list(ex.map(lambda c: verdict(c, v, llm, sections, subs, titles), todo))
        (R.HERE / f"results/{v}_e7.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        t = collections.defaultdict(collections.Counter)
        for r in rows:
            t[r["group"]][r["verdict"]] += 1
        print(v, {k: dict(c) for k, c in t.items()}, flush=True)
