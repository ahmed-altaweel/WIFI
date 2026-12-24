# Implementation Status — Vision Through WiFi

## Batch 0: Phase 0 — Golden Baseline & Regression Harness (Completed)

No production code or protected files were modified in Phase 0 (`git diff --name-only 9a6f5c5..HEAD` touches only docs, dependency files, and test/snapshot files).

### Completed Tasks & Commits

| Task ID | Commit | Summary |
|---|---|---|
| `P0-1` | `2c25f73` | Audited working tree, git history (`3ed183d`–`9a6f5c5`), and historical notebooks (`wifi_localization_analysis_and_tracking_(2).ipynb`, `wifi_localization_v5 (1).ipynb` at `ad881eb`); documented algorithm inventory and existing 24-test baseline in `docs/PROCESSING_PIPELINES.md`. |
| `P0-2` | `9207339` | Froze exact installed versions (Python `3.13.11`, 49 runtime + `pytest` transitive packages) in `central_controller/backend/requirements.lock`, pinned `central_controller/backend/requirements.txt`, and added `central_controller/backend/requirements-dev.txt` (`pytest==9.2.0`). |
| `P0-3` | `d8ef5a1` | Added `central_controller/backend/tests/golden/` with synthetic Notebook-native (`synthetic_notebook_native.csv`) and 6-file Receiver Agent (`synthetic_agent_rx1..6.csv`) fixtures and exact golden snapshots covering loaded dataframes, stage JSONs, `v5_arrays.npz`, `heatmap_Original.npz`, `heatmap_Improved.npz`, output CSVs, and `ProcessingManager.get_heatmap_frame` responses across **V5**, **Original**, and **Improved** (`local`, `nms`, `soft`, `excess`, `fresnel`). |
| `P0-4` | `e79cdab` | Added `receiver_agent/tests/test_acquisition_baseline.py` (deterministic byte snapshot `receiver_agent/tests/snapshots/acquisition_bytes.json.gz` for `RSSI.csv`, `RSSI.json`, `RSSI.jsonl` using `ReceiverAgent(config, scanner_adapter=...)` + fixed clock) and `integration_tests/test_acquisition_upload_discover_baseline.py` (`register → start → stop → upload → discover`). |

### Verification Commands & Results

1. **Pre-edit baseline (`P0-1`):**
   - Command: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests integration_tests -v`
   - Result: **24 passed, 1 warning in 61.74s** (11 tests in `receiver_agent/tests/test_receiver_agent.py`, 13 tests in `integration_tests/`).
2. **Clean-environment lockfile verification (`P0-2`):**
   - Command: Created clean Python `3.13.11` venv in `$env:TEMP\vtw_lock_verify` (without `--system-site-packages`), ran `pip install --no-deps -r central_controller\backend\requirements.lock`, and compared `pip freeze` against `central_controller\backend\requirements.lock`.
   - Result: **EXACT MATCH: 49 packages** (verified zero diff).
3. **Golden regression suite standalone (`P0-3`):**
   - Command: `$env:PYTHONPATH="central_controller\backend"; .\.venv\Scripts\python.exe -m pytest central_controller/backend/tests/golden -v`
   - Result: **10 passed in 91.30s** (including `test_golden_two_clean_runs_match` and `test_golden_perturbation_detected`).
4. **P0-4 repeatability check (run twice sequentially):**
   - Command: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests/test_acquisition_baseline.py integration_tests/test_acquisition_upload_discover_baseline.py -v` (executed twice)
   - Result: Run 1: **2 passed in 5.34s**; Run 2: **2 passed in 5.14s** (exact byte & SHA-256 match).
5. **Full Phase 0 suite (post all Phase 0 commits):**
   - Command: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests integration_tests central_controller/backend/tests -v`
   - Result: **36 passed, 1 warning in 151.33s** (`12` receiver agent + `14` integration + `10` golden).

### Golden Regression Check Status
- **Exact match confirmed:** All 10 tests in `central_controller/backend/tests/golden/test_golden_baselines.py` pass with exact array/scalar equality and `NaN == NaN` position equality (ignoring only runtime durations `runtime_s`/`duration_seconds`/`Seconds`/`Runtime (s)`, `run_id`, wall-clock metadata, and absolute `path`s). Deliberate single-value perturbations fail as expected.

### Approved Gated Exceptions Applied So Far
- **None** (Phase 0 made zero edits to production code or protected files).

### Discrepancies, Inventory Findings & Notes for Next Batch
- **Algorithm inventory mismatch (`P0-1`):** Confirmed **absent** from working tree, git history (`3ed183d`–`9a6f5c5`), and both historical notebooks (`ad881eb`): *Multi-Resolution Grid Localization*, *Regularized Least Squares / Ridge / Tikhonov*, *Radio Tomographic Imaging (RTI)*, and `wifi_rssi_logger.py`. Confirmed **present & protected**: **Original Localization**, **Improved Multi-Source Localization** (`excess`, `fresnel`, `local`, `nms`, `soft`), and **V5 Joint Localization**.
- **Real dataset discovered locally (gitignored):** `central_controller/data/datasets/uploaded-0a0fa0c201/all_raw_data_small_room_v6.csv` (53.31 MB, 388,120 rows, Notebook-native schema) and Receiver Agent recordings under `central_controller/data/recordings/` exist locally in gitignored runtime data. Because committing a 53 MB CSV to git would bloat the repository without owner instruction, `P0-3` snapshots use explicitly labelled synthetic fixtures (`central_controller/backend/tests/golden/fixtures/`). Ask the owner if an optional local-only or Git-LFS real-dataset golden check on `all_raw_data_small_room_v6.csv` is also desired.
- **Venv note:** `.venv/pyvenv.cfg` and `central_controller/.venv/pyvenv.cfg` have `include-system-site-packages = true`, so `pip freeze` in the workspace venvs includes unrelated global packages (`tensorflow`, `spacy`, etc.). `central_controller/backend/requirements.lock` locks the exact 49-package backend + `pytest` transitive closure and was verified against a clean isolated venv.
- **Next batch readiness:** Ready for Batch 1 (`Phase 1`: `P1-1` through `P1-10`, noting Plan Gate approval required before editing `P1-4` and `P1-10`).
