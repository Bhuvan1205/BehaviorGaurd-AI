"""Count real token spend for every OpenAI call and refuse new calls at the limit."""
import json, os, pathlib, threading

LIMIT_USD = 4.50
LEDGER = pathlib.Path(os.environ.get("RAGAS_LEDGER", pathlib.Path(__file__).parent / "spend.jsonl"))
PRICES = {"gpt-4o-mini": (0.15, 0.60), "gpt-6-luna": (0.10, 0.50), "gpt-6.1-terra": (1.00, 5.00)}  # US$ per million tokens: input, output
_lock = threading.Lock()


class BudgetReached(RuntimeError):
    pass


def spent():
    if not LEDGER.exists():
        return 0.0
    return sum(json.loads(l)["usd"] for l in LEDGER.read_text().splitlines() if l.strip())


def check():
    total = spent()  # read from disk, so parallel runs share one limit
    if total >= LIMIT_USD:
        raise BudgetReached(f"US${total:.2f} spent, limit is US${LIMIT_USD:.2f}")


def record(body, tag):
    use = body.get("usage") or {}
    model = next((m for m in PRICES if str(body.get("model", "")).startswith(m)), None)
    if not use:
        return
    if model is None:
        raise ValueError(f"no price for {body.get('model')}")
    pin, pout = PRICES[model]
    usd = (use["prompt_tokens"] * pin + use["completion_tokens"] * pout) / 1e6
    with _lock:
        with LEDGER.open("a") as f:
            f.write(json.dumps({"tag": tag, "model": model, "in": use["prompt_tokens"], "out": use["completion_tokens"], "usd": usd}) + "\n")


def sync_client(tag):
    import httpx
    def after(r):
        r.read()
        if r.status_code == 200:
            record(r.json(), tag)
    return httpx.Client(timeout=120, event_hooks={"request": [lambda r: check()], "response": [after]})


def async_client(tag):
    import httpx
    async def before(r):
        check()
    async def after(r):
        await r.aread()
        if r.status_code == 200:
            record(r.json(), tag)
    return httpx.AsyncClient(timeout=120, event_hooks={"request": [before], "response": [after]})
