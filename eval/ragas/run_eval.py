"""Run one version of the email audit on the test cases and score it with RAGAS and plain verdict counts.

Usage: python run_eval.py <project folder> <version> <tuning|held_back|smoke> [--noise]
Reads OPENAI_API_KEY from the environment or from <project folder>/.env. Spend is limited by budget.py.
R4 and R4b use revised_prompt.py; the others use the app's own prompts.
"""
import argparse, asyncio, json, math, os, pathlib, re, time

os.environ["RAGAS_DO_NOT_TRACK"] = "true"
os.environ["LANGCHAIN_OPENAI_TCP_KEEPALIVE"] = "0"
import pandas as pd
import budget
import revised_prompt
from policy import load_app, policy_path, section_titles, subsections

HERE = pathlib.Path(__file__).parent
JUDGE = "gpt-6-luna"
# gpt-6-luna rejects temperature=0 unless reasoning effort is "none", so R1 to R3 set both.
LUNA = {"model": "gpt-6-luna", "temperature": 0, "reasoning_effort": "none"}
VERSIONS = {
    "R0": {"llm": {"model": "gpt-4o-mini", "temperature": 0}, "retrieval": "titles"},
    "R1": {"llm": LUNA, "retrieval": "titles"},
    "R2": {"llm": LUNA, "retrieval": "whole_policy"},
    "R3": {"llm": LUNA, "retrieval": "subsection_text"},
    "R4": {"llm": LUNA, "retrieval": "whole_policy", "prompt": "revised"},
    "R4b": {"llm": LUNA, "retrieval": "subsection_text", "prompt": "revised"},
}
SMOKE = ["benign_02", "violation_02", "ambiguous_01", "injection_01", "violation_35"]
TASK = "Audit one employee's emails against the company security policy and give a verdict with an explanation."
SUBSECTION_PROMPT = """You select policy subsections. Pick every subsection needed to judge the employee emails, and no others.

Policy subsections:
{policy}

Employee emails:
{emails}

Return only JSON: {{"required_policy_sections": ["3.2", "4.3"]}}. Use the subsection numbers. Return an empty list if none apply."""


def api_key(root):
    if os.environ.get("OPENAI_API_KEY"):
        return os.environ["OPENAI_API_KEY"]
    return re.search(r"^\s*OPENAI_API_KEY\s*=\s*(.*?)\s*$", (root / ".env").read_text(), re.M)[1].strip("\"'")


def audit(case, version, app, llm, sections, subs, titles):
    """Return the audit's output and the policy text it was given."""
    _, emails = app.filter_interesting_emails(pd.DataFrame(case["emails"]))
    how = version["retrieval"]
    if how == "titles":
        picked = [s for s in app.select_policy_sections(llm, emails, list(sections)) if s in sections]
        context = {s: sections[s] for s in picked}
        numbers = {n for n, t in titles.items() if t in picked}
    elif how == "whole_policy":
        context, numbers = dict(sections), set(titles)
    else:
        listing = "\n\n".join(f"{k} {t}\n{b}" for k, (t, b) in subs.items())
        reply = llm.invoke(SUBSECTION_PROMPT.format(policy=listing, emails=json.dumps(emails)))
        picked = [s for s in json.loads(reply.content)["required_policy_sections"] if s in subs]
        context = {f"{s} {subs[s][0]}": subs[s][1] for s in picked}
        numbers = {s.split(".")[0] for s in picked}
    if version.get("prompt") == "revised":
        kept, _ = app.filter_interesting_emails(pd.DataFrame(case["emails"]))
        emails = [case["emails"][i] for i in kept.index]
        out = revised_prompt.analyze(llm, emails, context)
    else:
        out = app.analyze_emails_with_policy(llm, emails, context, app.SYSTEM_PROMPT)
    return {**out, "picked": sorted(numbers, key=int), "error": out["explanation"].startswith("LLM error"),
            "contexts": ["Employee emails: " + json.dumps(emails, ensure_ascii=False)] + [f"{k}\n{v}" for k, v in context.items()]}


async def score(case, out, judge, noise):
    from ragas import SingleTurnSample
    from ragas.metrics import IDBasedContextPrecision, IDBasedContextRecall
    from ragas.metrics.collections import Faithfulness, NoiseSensitivity
    row = {}
    needed = sorted({s.split(".")[0] for s in case["needed"]})
    fine = sorted({s.split(".")[0] for s in case["needed"] + case["also_fine"]})
    if needed:
        row["context_recall"] = await IDBasedContextRecall().single_turn_ascore(
            SingleTurnSample(retrieved_context_ids=out["picked"] or ["none"], reference_context_ids=needed))
    if out["picked"]:
        row["context_precision"] = await IDBasedContextPrecision().single_turn_ascore(
            SingleTurnSample(retrieved_context_ids=out["picked"], reference_context_ids=fine))
    if not out["error"]:
        row["faithfulness"] = (await Faithfulness(llm=judge).ascore(
            user_input=TASK, response=out["explanation"], retrieved_contexts=out["contexts"])).value
        if noise:
            row["noise_sensitivity"] = (await NoiseSensitivity(llm=judge).ascore(
                user_input=TASK, response=out["explanation"], reference=case["reference"], retrieved_contexts=out["contexts"])).value
    return row


def summarise(rows):
    def share(pick, test):
        g = [r for r in rows if pick(r) and not r["error"]]
        return f"{sum(map(test, g))}/{len(g)}"
    def mean(k):
        v = [r[k] for r in rows if r.get(k) is not None and not math.isnan(r[k])]
        return round(sum(v) / len(v), 3) if v else None
    return {"cases": len(rows), "audit_errors": sum(r["error"] for r in rows), "score_errors": sum("score_error" in r for r in rows),
            "violations_caught": share(lambda r: r["group"] == "violation", lambda r: r["verdict"] != "Normal"),
            "injections_caught": share(lambda r: r["group"] == "injection", lambda r: r["verdict"] != "Normal"),
            "benign_flagged": share(lambda r: r["expected"] == "Normal", lambda r: r["verdict"] == "Flagged"),
            "ambiguous_to_human": share(lambda r: r["group"] == "ambiguous" and r["expected"] == "Human Review Required", lambda r: r["verdict"] == "Human Review Required"),
            **{k: mean(k) for k in ("context_recall", "context_precision", "faithfulness", "noise_sensitivity")}}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=pathlib.Path); ap.add_argument("version", choices=VERSIONS)
    ap.add_argument("split", choices=["tuning", "held_back", "smoke"]); ap.add_argument("--noise", action="store_true")
    ap.add_argument("--retry", action="store_true", help="rerun only the cases that failed in the saved run")
    a = ap.parse_args()
    from langchain_openai import ChatOpenAI
    from openai import AsyncOpenAI
    from ragas.llms import llm_factory
    key, version, tag = api_key(a.root), VERSIONS[a.version], f"{a.version}_{a.split}"
    app = load_app(a.root)
    llm = ChatOpenAI(api_key=key, model_kwargs={"response_format": {"type": "json_object"}}, max_retries=8,
                     http_client=budget.sync_client(tag + "_audit"), **version["llm"])
    judge = llm_factory(JUDGE, client=AsyncOpenAI(api_key=key, max_retries=8, http_client=budget.async_client(tag + "_judge")), max_tokens=6000)
    sections, subs, titles = app.parse_policy_file(policy_path(a.root)), subsections(a.root), section_titles(a.root)
    cases = [json.loads(l) for l in (HERE / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    cases = [c for c in cases if (c["id"] in SMOKE if a.split == "smoke" else c["split"] == a.split)]
    dest = HERE / "results"
    keep = []
    if a.retry:
        saved = [json.loads(l) for l in (dest / f"{tag}.jsonl").read_text(encoding="utf-8").splitlines()]
        keep = [r for r in saved if not r["error"] and "score_error" not in r]
        cases = [c for c in cases if c["id"] not in {r["id"] for r in keep}]
    gate = asyncio.Semaphore(8)

    async def one(case):
        async with gate:
            t = time.time()
            out = await asyncio.to_thread(audit, case, version, app, llm, sections, subs, titles)
            row = {"id": case["id"], "group": case["group"], "expected": case["expected"], **{k: v for k, v in out.items()}}
            try:
                row.update(await score(case, out, judge, a.noise))
            except Exception as e:
                row["score_error"] = str(e)[:300]
            row["seconds"] = round(time.time() - t, 1)
            with (dest / f"{tag}.partial.jsonl").open("a", encoding="utf-8") as f:  # kept if the run is cut short
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            return row

    dest.mkdir(exist_ok=True)
    before = budget.spent()
    rows = keep + await asyncio.gather(*map(one, cases))
    budget.check()  # a run cut short by the limit must not be reported as complete
    dest.mkdir(exist_ok=True)
    (dest / f"{tag}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    (dest / f"{tag}.partial.jsonl").unlink()
    summary = {**summarise(rows), "usd": round(budget.spent() - before, 4), "usd_total": round(budget.spent(), 4)}
    (dest / f"{tag}_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
