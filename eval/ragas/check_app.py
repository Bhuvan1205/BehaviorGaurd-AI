"""Run the app's own batch function on the 120 cases with a stand-in database, and compare with the saved R4 verdicts.
Usage: python check_app.py <project folder> [<part> <parts>]"""
import importlib.util, json, os, pathlib, sys, types
os.environ["LANGCHAIN_OPENAI_TCP_KEEPALIVE"] = "0"
import pandas as pd
import budget
from run_eval import api_key

HERE, root = pathlib.Path(__file__).parent, pathlib.Path(sys.argv[1])
part, parts = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 2 else (0, 1)
cases = {c["id"]: c for c in list(map(json.loads, (HERE / "cases.jsonl").read_text(encoding="utf-8").splitlines()))[part::parts]}
saved = {}


class Cursor:
    def execute(self, sql, args):
        if "INSERT" in sql:
            saved[args[1]] = {"verdict": args[3], "explanation": args[4], "sections": args[5]}
        elif "COUNT(1)" in sql:
            self.rows = [{"email_count": sum(len(c["emails"]) for c in cases.values())}]
        else:
            self.rows = [{**e, "email_date": pd.Timestamp(e["email_date"])} for e in cases[args[0]]["emails"]]
    def fetchone(self): return self.rows[0]
    def fetchall(self): return self.rows
    def close(self): pass


conn = types.SimpleNamespace(commit=lambda: None, rollback=lambda: None, close=lambda: None)
sys.modules.update({"app": types.ModuleType("app"), "app.api": types.ModuleType("app.api"), "app.api.db": types.ModuleType("app.api.db")})
sys.modules["app.api.db"].get_cursor = lambda: (conn, Cursor())
spec = importlib.util.spec_from_file_location("email_pipeline", root / "app/services/email_pipeline.py")
app = importlib.util.module_from_spec(spec); spec.loader.exec_module(app)
Chat = app.ChatOpenAI
app.ChatOpenAI = lambda **k: Chat(**k, http_client=budget.sync_client("app_check"))  # only to count spend
os.environ["OPENAI_API_KEY"] = api_key(root); os.environ.pop("OPENAI_MODEL_NAME", None)
status = app.run_email_pipeline_for_batch("2026-06-20", pd.DataFrame({"user_id": list(cases), "anomaly_flag": True}))
r4 = {r["id"]: r["verdict"] for f in ("tuning", "held_back") for r in map(json.loads, (HERE / f"results/R4_{f}.jsonl").read_text(encoding="utf-8").splitlines())}
print(json.dumps({"status": status, "cases": len(cases), "saved": len(saved), "errors": sum(s["explanation"].startswith("LLM error") for s in saved.values()),
                  "as_labelled": sum(saved[i]["verdict"] == cases[i]["expected"] for i in saved),
                  "differs_from_R4": [(i, r4[i], saved[i]["verdict"]) for i in saved if saved[i]["verdict"] != r4[i]]}))
