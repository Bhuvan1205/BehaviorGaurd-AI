# Pipeline correctness check

This is a mechanical pipeline check, not a labeled model evaluation. It records the current feature/model path and the smoke metrics from the repository's June demo inputs.

## Scope and environment

- Python 3.11.7, scikit-learn 1.3.2.
- The local PostgreSQL port (5433) was closed, so database writes, migrations, and live API upload/status behavior could not be exercised.
- The input-to-inference path was exercised with a fake cursor for user mapping and feature history. The June 20 run used June 13 generated feature rows as prior history.
- The FastAPI module imported and edited Python modules compiled. The prior smoke assertion checked the former hybrid flag; inference has since been aligned to V6's HDBSCAN-only primary flag.

## Demo batch scores (prior hybrid smoke run)

| Batch | Windows | Users | HDBSCAN flags | IF flags | Hybrid flags | Hybrid rate |
|---|---:|---:|---:|---:|---:|---:|
| 2026-06-13 | 562 | 60 | 97 (17.3%) | 132 (23.5%) | 206 (36.7%) | 36.7% |
| 2026-06-20 | 529 | 60 | 101 (19.1%) | 164 (31.0%) | 238 (45.0%) | 45.0% |

These counts were recorded while the app's primary flag was HDBSCAN OR IF; they are not the final HDBSCAN-only app output. The demo files have no verified threat labels, so they provide no precision, recall, or false-positive estimate.

## Input distribution comparison

June demo features were compared with the causal model's fitted `StandardScaler` reference:

| Feature | June demo mean | Training mean | Training scale | Demo share beyond 3 training SDs |
|---|---:|---:|---:|---:|
| `z_logon` | 0.206 | -0.004 | 0.998 | 4.77% |
| `z_pcs` | -0.003 | -0.010 | 0.320 | 0.73% |
| `logon_deviation` | 0.107 | -0.002 | 0.510 | 11.46% |
| `device_deviation` | 0.013 | 0.000 | 0.120 | 1.19% |
| `device_ratio` | 0.571 | 0.503 | 0.057 | 0.64% |
| `burst_score` | 0.758 | 0.366 | 0.322 | 6.32% |
| `hour_deviation` | 0.922 | 4.392 | 1.726 | 0.64% |
| `session_gap` | 15.958 | 13.984 | 16.016 | 2.11% |
| `logon_logoff_ratio` | 0.872 | 0.557 | 0.492 | 0.00% |
| `night_activity_flag` | 0.110 | 0.039 | 0.194 | 11.00% |

The large mismatch in `hour_deviation`, `burst_score`, `logon_logoff_ratio`, and night activity is a likely reason the candidate Isolation Forest flags many demo windows. This needs a labeled or controlled benchmark before deciding whether to change features or thresholds.

## Pipeline checks and limits

- Upload parsing maps employee IDs to UUIDs and rejects files without the required columns. An empty ID list now returns an empty batch cleanly.
- Features use a causal history of up to 20 earlier windows, including earlier windows in the current upload. Training and online feature builders matched on the training script's 200-row parity check.
- The model feature list is checked against the runtime feature order. V6's primary `anomaly_flag` is HDBSCAN risk (`risk_score > 0.6`); IF is a separate comparison signal and can form an optional intersection (“high confidence”). The app had drifted to an HDBSCAN OR IF flag and has now been corrected to HDBSCAN-only. V6 has no 1% rule.
- Risk-score persistence fields exist in `Database/DB M8.sql`. A live insert/commit check remains outstanding because PostgreSQL was unavailable.
- Same-date uploads now receive distinct filenames. Alert history now excludes batches later than the batch being processed.
- HDBSCAN is still fitted on each upload with a live-batch minimum size of 15 and dynamic cluster parameters. The notebook uses a minimum group size of 100 and fixed 50/10 parameters. App results remain distinct from full-population research results; see `HDBSCAN_VALIDATION.md` for the recorded research baseline and validation plan.
