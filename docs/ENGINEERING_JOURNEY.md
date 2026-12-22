# Engineering journey

This page traces how BehaviorGuard-AI was built and then stress-tested, using the commit history, the research notes in `docs/paper_notes/` and the evaluation log in `eval/`. Each stage lists what we built, what we learned, and what that changed.

## Phase 1: research models, V0 to V6 (Jan–Mar 2026)

| Version | Idea | What it taught us |
|---|---|---|
| V0 | Contextual risk profile: who the user is (role, privileges, tenure) from LDAP/HR data | Context is the starting point of a UEBA system |
| V1 | Logon behavior: per-user statistical baselines and z-score deviations | Personal baselines are the core signal; fixed thresholds over-alert |
| V2 | Isolation Forest on engineered logon features | First learning-based detector; one global model inflates anomalies in some shifts |
| V3 | Shift-wise K-Means peer groups + one Isolation Forest per group | Peer- and shift-aware calibration stabilized alert rates. (Ground truth later showed this was the strongest single idea.) |
| V4 | Validation and explainability: injected anomalies, random-forest explainer, stability and sensitivity studies | (Later found: the injection labels had been shuffled by an index bug.) |
| V5 | Expanded behavioral features and organizational context | Richer features; HDBSCAN explored to avoid choosing k |
| V6 | HDBSCAN per shift × role + IF, hybrid risk `0.6·noise + 0.4·(1−p)` | The published model: 3.37 M hourly windows, 27 contexts |

Notes for each version: [`docs/paper_notes/V0.md` … `V6.md`](paper_notes/). Notebooks: `notebooks/`.

## Phase 2: from notebook to product (Mar–Jun 2026)

- **Backend (FastAPI).** Layered routes → services → core. DB-backed session tokens instead of JWT, for instant revocation. Background pipeline jobs with polling. A single-query dashboard endpoint built from nine CTEs.
- **Database (PostgreSQL).** Six schemas and eight migrations. Range-partitioned tables (M5–M7) were later flattened (M8) once we measured that partitioning bought nothing at this scale.
- **Email stage (RAG).** Select the top 5% of anomalous users, correlate their emails with anomalous windows in time, apply a heuristic filter, then run a two-call LLM audit against the parsed security policy. Verdicts use structured output.
- **Frontend (React + Vite + Tailwind).** Organization dashboard, alert case management, per-user investigation, upload and pipeline monitor, and email audit center, with light and dark themes.
- **Deployment.** Docker Compose locally. A hosted demo ran on Render, Vercel and Supabase, and its constraints shaped several commits (uvicorn starts before migrations, a fast-path schema check, WAN-friendly bulk inserts). The hosted demo has since been retired; the project runs locally.
- **Paper.** The V6 pipeline and email stage were published as *BehaviorGuard-AI: A Context Aware UEBA Framework for Insider Threat Detection Using Unsupervised Behavioral Analytics*.

## Phase 3: testing against ground truth (Nov 30 – Dec 20, 2026)

The paper had no evaluation against real insider labels. We built a separate evaluation suite (`eval/`), using the official CERT answer key and leaving the original models untouched.

| Step | Question | Finding | Consequence |
|---|---|---|---|
| **E0** | Does the paper reproduce? Does the app match it? | The paper reproduces (99.3% row agreement). The **app computed 8 of 10 features differently**, so its IF flagged 23.6% of windows instead of 6.3%. App HDBSCAN results depended on who was in the upload | Rewrote `feature_engine.py` to be causal and research-matching; retrained the IF |
| **E1** | How does it do on the 5 real r6.2 insiders? | HDBSCAN AUC 0.54 (≈ chance), IF 0.88, V3 0.92. The OR hybrid doubled alerts for no extra recall | Stopped treating HDBSCAN as the main detector |
| **E2** | Do the synthetic injections validate it? | The `is_injected` tags had lift 0.98, so they were effectively random (index bug). On injections we rebuilt: IF 0.96, HDBSCAN 0.73 | All later work uses the CERT answers |
| **E3** | Ablations and other detectors | Simple max-z rules and an autoencoder beat the global IF on injections. All 10 features dilute the IF | Motivated new, targeted features |
| **E4** | Stability | IF seeds agree (Jaccard 0.90–0.93). HDBSCAN subsamples agree only 0.36–0.61 | HDBSCAN must be fitted once and frozen |
| **E5** | Analyst workload | The app's "3 anomalous days in the lookback" rule alerted 74% of users | Moved to fixed alert budgets |
| **E6** | Explanations | The RF explainer learned a different target (Spearman −0.52 with the IF). Per-row IF attribution names the right feature 93–100% of the time | Per-row attribution recommended |
| **E7** | Email stage | Heuristic recall 1.0. The LLM flagged 70% of benign batches and was fooled by 6 of 10 prompt injections | Hardening listed as open work |
| **E8** | More insiders: r4.2 + r5.2 + r6.2 (174 insiders) | HDBSCAN 0.78, IF 0.89, V3 0.93. **USB data theft is invisible to logon-only features** | USB events added in E9 |
| **Frozen release** | The causal IF trained on r6.2, tested unchanged on r4.2 / r5.2 | Clean methodology, but 53–55% recall at 7–9% FPR; 90% recall needs ~22% FPR | Locked as the baseline |
| **E9** | Improve with a proper split | Sealed test: AUC 0.93 vs 0.83; recall at 5%: 0.62 vs 0.20 | New model |
| **E9b** | One alert per user-day | 88% of malicious days, 49/49 insiders at ~57 alerts/day per 1,000 users | Alerting rule |
| **E9c** | Can it run live? | 99.3% of scores identical to batch, same recall; 45 ms per hourly batch | Streaming scorer |

## Phase 4: integration and cleanup (Dec 20, 2026)

- **Model switch.** E9 integrated into the app behind `BEHAVIORGUARD_MODEL` (default `v6`, which is unchanged and verified row-for-row). This added raw logon/USB event uploads and admin-only `/stream/events`, `/stream/flush` and `/stream/status`.
- **Rebuild for the app's runtime.** The E9 bundle was rebuilt for the app's scikit-learn 1.3.2. Window scores have Spearman 0.989 with the evaluated build; validation user-day recall is 0.49 vs 0.52.
- **Cleanup.** The hosted demo and every hard-coded credential were removed; configuration comes from `.env`.
- **Documentation.** The technical report was updated, and this documentation set was written.

## Phase 5: more data, fewer false alarms (Dec 22, 2026)

- **Question.** E9 found every insider only at about 57 alerts a day per 1,000 users, with fewer than 1 in 100 alerts real. Would the logs it ignored help?
- **Change (E10).** File, email and web logs were added, and a second-stage ranker now scores whole user-days.
- **Result.** At 5 alerts a day per 1,000 held-out users, malicious days caught rose from 16% to 68%, and real alerts from 4.0% to 17.0%.
- **What did not help.** Peer-group and event-sequence features added almost nothing once web data was in. Attack scenario 4, absent from training, stayed weak at small budgets.
- **Integration.** E10 is now the app's default model for raw events, by upload or live stream. The trees are stored as plain arrays, so the app keeps scikit-learn 1.3.2. The app fixes its alert line in advance: at the default setting it caught 71% of malicious days on the held-out users at 6.6 alerts a day, with 86.5% of alerts false.

## Lessons

1. **Evaluate against ground truth early.** Months of design rested on synthetic labels that turned out to be shuffled.
2. **Training/serving skew is real.** The app and the notebooks disagreed on 8 of 10 features, and nobody noticed until a parity test.
3. **Look-ahead hides in feature engineering.** Whole-period per-user statistics make offline results look better than anything deployable.
4. **A sealed test set is a discipline, not a file.** `e9_final_test.py` refuses to run twice, and every extra look is disclosed.
5. **Report the workload, not just AUC.** "Alerts per day per 1,000 users" is what an analyst lives with.
