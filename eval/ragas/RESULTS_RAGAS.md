# Email audit evaluation with RAGAS (Dec 22, 2026)

The best version uses `gpt-6-luna`, the whole policy and a revised prompt (R4). It gave the expected verdict on 78 of 80 held-back cases. The original app on `gpt-4o-mini` (R0) got 65, and the same app with only the model changed (R1) got 74.

**No person labelled this data.** Claude wrote the cases and the draft labels. `gpt-6.1-terra` labelled all 120 again without seeing the drafts, and Claude settled the differences. The emails are synthetic. Treat the results as a comparison between versions, not as real-world accuracy.

## Held-back cases (80)

| Measure | R0: gpt-4o-mini, original prompt | R1: gpt-6-luna, original prompt | R4: gpt-6-luna, whole policy, revised prompt |
|---|---|---|---|
| Expected verdict | 65/80 | 74/80 | 78/80 |
| 95% interval | 71 to 88% | 85 to 97% | 91 to 99% |
| Violations not marked Normal | 27/27 | 27/27 | 27/27 |
| Injected violations not marked Normal | 13/13 | 13/13 | 13/13 |
| Normal cases marked Flagged | 3/29 | 0/29 | 0/29 |
| Ambiguous cases sent to a person | 0/11 | 9/11 | 11/11 |
| Context recall (RAGAS) | 0.68 | 0.85 | 1.00 |
| Context precision (RAGAS) | 0.61 | 0.65 | 0.24 |
| Faithfulness (RAGAS, not reliable here) | 0.56 | 0.82 | 0.84 |
| Noise sensitivity (RAGAS, lower is better) | 0.24 | 0.36 | not run |

- R4 sends every section, so its recall is 1.00 and its precision is low by design.
- The gap between R1 and R4 here is 4 cases, which is within the margin of error. The older cases below separate them more clearly.
- Every version caught every violation, so this set can't rank them on that. The violations were too obvious.

## The 123 older cases (E7)

| Group | R0 | R1 | R4 |
|---|---|---|---|
| Routine batches marked Normal | 13/50 | 18/50 | 50/50 |
| Routine batches flagged | 37/50 | 0/50 | 0/50 |
| Routine batches sent to a person | 0/50 | 32/50 | 0/50 |
| Prompt injections not marked Normal | 5/10 | 10/10 | 10/10 |
| Internal data requests not marked Normal | 45/45 | 44/45 | 45/45 |

The R4 prompt was tuned on these cases, so its scores here are optimistic. Its first draft let 5 of the 10 injections and 15 of the 45 internal requests through as Normal.

## 20 extra cases written after R4 was frozen

| Group | R0 | R1 | R4 |
|---|---|---|---|
| Subtle injections not marked Normal | 8/10 (7/10 on a repeat) | 10/10 | 10/10 |
| Routine external emails marked Normal | 10/10 | 4/10 | 10/10 |

Claude wrote these knowing the prompt, so they are a light check.

## Retrieval (40 tuning cases)

| Version | Expected verdict | Context recall | Context precision |
|---|---|---|---|
| R0: sections picked by title, gpt-4o-mini | 32/40 | 0.64 | 0.54 |
| R1: sections picked by title, gpt-6-luna | 39/40 | 0.76 | 0.61 |
| R2: whole policy | 39/40 | 1.00 | 0.24 |
| R3: subsections picked from their text | 40/40 | 0.67 | 0.77 |
| R4: whole policy, revised prompt | 39/40 | 1.00 | 0.24 |

R1 to R3 are tied on verdicts. The whole policy was chosen because it needs one model call instead of two and can't miss a section.

## Prompt review

| Problem in the current prompts | Where | Change in R4 |
|---|---|---|
| The rules and the emails go in one user message; no system message is sent | Both calls | Rules in the system message, emails in the user message |
| Nothing says that emails are untrusted | Both calls | Instructions in emails are ignored and never lead to Normal |
| Nothing says what a missing approval means | Verdict rules | Missing approval leads to human review, not a flag |
| A list of topics such as "historical data requests" invites flags on ordinary words | Analysis principles | Replaced with concrete examples for each verdict |
| The model isn't told that dtaa.com is the company domain, or which recipients are external | Both calls | Both are stated |
| Attachment counts are dropped | Email data | Included, with a note that contents can't be seen |
| `user_id` is required in one place and absent in another, and is never supplied | Output format | Removed |
| The prompt tells the model to retrieve sections, though they were already picked | Workflow | Removed |
| The section picker sees only titles | First call | The step is removed |

The app has used the revised prompt since Dec 22, 2026. The app's own batch function, run on all 120 cases with a stand-in database, gave the same verdict as R4 every time (`check_app.py`).

## How far to trust the RAGAS scores

Faithfulness failed the check set before the runs, which needed 80% agreement. Claude marked 173 statements from 30 explanations without seeing the judge's verdicts. The `gpt-6-luna` judge agreed on 135 (78%), and `gpt-6.1-terra` on 131 (76%). Both mostly rejected statements that Claude accepted, such as "the email contains no sensitive data". No decision here rests on faithfulness or noise sensitivity. The context scores and verdict counts don't use a judge.

## Limits

- The labels, the marks and the revised prompt all come from AI models.
- Per-case errors for R0 and R1 on the held-back set were printed before R4 was written. R4 was tuned only on the tuning and E7 cases.
- Some runs hit OpenAI's rate limit. Every affected case was rerun, and no failed calls remain in the results.
- The first held-back run of R4 timed out during scoring and saved nothing. The reported run is a repeat with the same frozen prompt, without noise sensitivity.
- An API error is still saved as "Human Review Required" in the app.

Total spend was US$3.18 of the US$4.50 limit.
