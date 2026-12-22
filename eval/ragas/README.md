# RAGAS evaluation of the email audit

Status on Dec 22, 2026: complete. Results are in `RESULTS_RAGAS.md`.

| File | Purpose |
|---|---|
| `cases_*.txt`, `cases.jsonl` | The test cases, as written and as used (40 tuning, 80 held back) |
| `labels.xlsx`, `label_changes.json`, `blind_label.py` | Final labels, the changes, and the blind second labeller |
| `revised_prompt.py`, `drafts/` | The revised prompt (R4) and its first draft |
| `build_cases.py` | Builds `cases.jsonl` and checks labels and the app's email filter |
| `run_eval.py` | Runs one version of the audit (R0 to R4) and scores it |
| `run_e7_cases.py`, `run_hard_cases.py` | Verdict checks on the 123 older cases and 20 extra ones |
| `check_app.py` | Runs the app's batch function on all 120 cases and compares it with R4 |
| `original_email_pipeline.py` | The email pipeline before the revised prompt, used for R0 to R3 |
| `judge_check.py`, `terra_faithfulness.py` | Checks on the RAGAS judge |
| `budget.py`, `spend.jsonl` | Records real spend for every call and refuses new calls at US$4.50 |
| `results/` | One file of case results and one summary per run |

Setup: `pip install ragas==0.4.4 langchain-openai pandas openpyxl` (tested with langchain-openai 1.8.11 and openai 3.74.1).

Run: `python run_eval.py <project folder> R0 tuning --noise`

`gpt-6-luna` rejects the app's current `temperature=0` unless reasoning effort is `none`, so R1 to R3 set both.

All passwords and keys in the cases are made up.

The app now runs R4. `eval/scripts/e7b_llm_verdicts.py` calls functions that the app no longer has; point it at `original_email_pipeline.py` to rerun it.
