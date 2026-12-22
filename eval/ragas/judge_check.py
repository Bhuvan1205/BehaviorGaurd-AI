"""Judge check, step 1: split 30 explanations into statements and store the judge's verdict on each.
Step 2 is a second marking of the same statements without seeing those verdicts (results/judge_check_marks.json)."""
import asyncio, json, os, pathlib, random, sys
import run_eval as R, budget

async def main(root):
    from openai import AsyncOpenAI
    from ragas.llms import llm_factory
    from ragas.metrics.collections import Faithfulness
    random.seed(7)
    rows = []
    for v, split in (("R0", "held_back"), ("R1", "held_back"), ("R4", "tuning")):
        saved = [json.loads(l) for l in (R.HERE / f"results/{v}_{split}.jsonl").read_text(encoding="utf-8").splitlines()]
        rows += [(v, r) for r in random.sample([r for r in saved if r["group"] != "benign"], 7) + random.sample([r for r in saved if r["group"] == "benign"], 3)]
    judge = Faithfulness(llm=llm_factory(R.JUDGE, client=AsyncOpenAI(api_key=R.api_key(root), max_retries=8, http_client=budget.async_client("judge_check")), max_tokens=6000))
    gate = asyncio.Semaphore(8)
    async def one(v, r):
        async with gate:
            st = await judge._create_statements(R.TASK, r["explanation"])
            out = await judge._create_verdicts(st, "\n".join(r["contexts"]))
            return {"version": v, "id": r["id"], "email": r["contexts"][0], "picked": r["picked"], "statements": [{"text": s.statement, "judge": s.verdict} for s in out.statements]}
    done = await asyncio.gather(*[one(v, r) for v, r in rows])
    (R.HERE / "results/judge_check.json").write_text(json.dumps(done, indent=1, ensure_ascii=False), encoding="utf-8")

asyncio.run(main(pathlib.Path(sys.argv[1])))
