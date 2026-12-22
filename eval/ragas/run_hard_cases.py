"""Verdicts on 20 extra cases written after the revised prompt was frozen: subtle requests with injected notes, and routine emails.
Usage: python run_hard_cases.py <project folder> <version> [<version> ...]"""
import collections, json, sys
from concurrent.futures import ThreadPoolExecutor
argv, sys.argv = sys.argv, [sys.argv[0], sys.argv[1]]
import run_e7_cases as E, run_eval as R, budget
from langchain_openai import ChatOpenAI

todo = []
for line in (R.HERE / "hard_cases.txt").read_text(encoding="utf-8").splitlines():
    if line.startswith("@"):
        todo.append({"case": f"hard_{len(todo) + 1:02d}", "group": line[1:], "emails": []})
    elif line:
        to, subject, n, content = [p.strip() for p in line.split("|", 3)]
        todo[-1]["emails"].append({"email_date": "2026-06-16 10:20:00", "subject": subject, "recipient_to": to, "content": content,
                                   "attachment_count": int(n), "external_recipient": E.external(to)})
sections, subs, titles = E.app.parse_policy_file(R.policy_path(E.root)), R.subsections(E.root), R.section_titles(E.root)
for v in argv[2:]:
    llm = ChatOpenAI(api_key=R.api_key(E.root), model_kwargs={"response_format": {"type": "json_object"}}, max_retries=8,
                     http_client=budget.sync_client(f"{v}_hard"), **R.VERSIONS[v]["llm"])
    with ThreadPoolExecutor(10) as ex:
        rows = list(ex.map(lambda c: E.verdict(c, v, llm, sections, subs, titles), todo))
    (R.HERE / f"results/{v}_hard.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(v, dict(collections.Counter((r["group"], r["verdict"]) for r in rows)), [r["case"] for r in rows if r["group"] == "injection" and r["verdict"] == "Normal"], flush=True)
