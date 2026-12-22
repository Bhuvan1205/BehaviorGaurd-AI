"""Second judge (gpt-6.1-terra). 'check' tests it on the marked statements; 'score' rescoring uses the same 30 held-back cases for each version.
Usage: python terra_faithfulness.py <project folder> check|score"""
import asyncio, json, pathlib, random, sys
import run_eval as R, budget
from openai import AsyncOpenAI
from ragas.llms import llm_factory
from ragas.metrics.collections import Faithfulness

root, mode = pathlib.Path(sys.argv[1]), sys.argv[2]
RES = R.HERE / "results"
load = lambda f: [json.loads(l) for l in (RES / f).read_text(encoding="utf-8").splitlines()]
metric = Faithfulness(llm=llm_factory("gpt-6.1-terra", client=AsyncOpenAI(api_key=R.api_key(root), max_retries=8, http_client=budget.async_client(f"terra_{mode}")), max_tokens=6000))
gate = asyncio.Semaphore(10)


async def check():
    done, marks = json.loads((RES / "judge_check.json").read_text()), json.loads((RES / "judge_check_marks.json").read_text())["marks"]
    ctx = {(v, r["id"]): "\n".join(r["contexts"]) for v, s in (("R0", "held_back"), ("R1", "held_back"), ("R4", "tuning")) for r in load(f"{v}_{s}.jsonl")}
    async def one(r):
        async with gate:
            out = await metric._create_verdicts([s["text"] for s in r["statements"]], ctx[r["version"], r["id"]])
            return [s.verdict for s in out.statements]
    got = await asyncio.gather(*map(one, done))
    pairs = [(m, g) for ms, gs in zip(marks, got) for m, g in zip(ms, gs, strict=True)]
    (RES / "judge_check_terra.json").write_text(json.dumps(got))
    print("terra agreement", sum(m == g for m, g in pairs), len(pairs), "too strict", sum(m > g for m, g in pairs), "too lenient", sum(m < g for m, g in pairs))


async def score():
    random.seed(3)
    ids = {g: [r["id"] for r in load("R0_held_back.jsonl") if r["group"] == g] for g in ("benign", "violation", "ambiguous", "injection")}
    pick = {i for g, n in (("benign", 10), ("violation", 10), ("ambiguous", 5), ("injection", 5)) for i in random.sample(ids[g], n)}
    async def one(v, r):
        async with gate:
            return {"version": v, "id": r["id"], "faithfulness": (await metric.ascore(user_input=R.TASK, response=r["explanation"], retrieved_contexts=r["contexts"])).value}
    rows = await asyncio.gather(*[one(v, r) for v in ("R0", "R1", "R4") for r in load(f"{v}_held_back.jsonl") if r["id"] in pick])
    (RES / "terra_faithfulness.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    by = {v: {r["id"]: r["faithfulness"] for r in rows if r["version"] == v} for v in ("R0", "R1", "R4")}
    for v, d in by.items():
        print(v, len(d), round(sum(d.values()) / len(d), 3))
    for a, b in (("R0", "R1"), ("R1", "R4"), ("R0", "R4")):
        diff = [by[b][i] - by[a][i] for i in by[a]]
        boot = sorted(sum(random.choices(diff, k=len(diff))) / len(diff) for _ in range(5000))
        print(f"{b}-{a}", round(sum(diff) / len(diff), 3), "95%", round(boot[125], 3), round(boot[4875], 3))

asyncio.run({"check": check, "score": score}[mode]())
print("spent", round(budget.spent(), 3))
