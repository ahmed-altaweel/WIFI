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

---

## Batch 1: Backend Reliability, Integrity, State Machine & Reconciliation (Completed)

Executed tasks: **`P1-1`, `P1-2`, `P1-3`, `P2-1`, `P2-2`, `P2-4`, `P2-5`**.

Protected-file audit (`git diff --name-only f23d72d..HEAD`): **ZERO protected files modified** (no changes to `processing/pipeline_a/`, `processing/pipeline_b/`, `processing/shared/`, `processing_manager.py`, `ProcessingPage.jsx`, `ConfigConfigurator.jsx`, `network_scanner.py`, `wifi_reader.py`, `data_validator.py`, `local_storage.py`, or `device_info.py`).

### Completed Tasks & Commits

| Task ID | Commit(s) | Summary |
|---|---|---|
| `P1-1` | `ef8f599` | Fixed `UploadManager.complete_upload` and `init_upload` (`central_controller/backend/app/services/upload_manager.py`) to commit `Failed` status and unlink mismatched `.part` files before broadcasting/raising 422, and reset offsets to `0` for `Failed` uploads (`central_controller/backend/tests/test_p1_1_upload_failure_recovery.py`). |
| `P1-2` | `7967a07` | Validated `filename_pattern` placeholders against `("session_id", "receiver_id", "recording_id", "date", "format")` in `StorageManager.validate_storage_config` and avoided overwriting files with different SHA-256 checksums by appending `_{recording_id}` (and counter if needed) in `StorageManager.resolve_destination_path` + `UploadManager.complete_upload` (`central_controller/backend/tests/test_p1_2_storage_collision_and_placeholders.py`). |
| `P1-3` | `258bb3f`, `bbf5f02` | Updated `ReceiverAgent._handle_upload_status` (`receiver_agent/agent/agent.py`) to emit `upload_error` and `CommunicationManager._handle_device_event` to log `upload_error` and legacy `"Upload failed..."` messages as `upload_failed` activity without changing recording/device status (`integration_tests/test_p1_3_upload_error_independence.py`, aligned in `bbf5f02` with `P2-1` terminal-state guard). |
| `P2-4` | `91378fe` | Backed up local `central_controller/data/controller.db` to gitignored `central_controller/data/controller.db.bak-p2-4`; added `UTCDateTime` (`TypeDecorator`) across all ORM timestamp columns in `central_controller/backend/app/database/models_orm.py` and normalized `scheduled_start_at` in `SessionManager` so naive SQLite rows read back as UTC without altering SQLite storage format or measurement files (`central_controller/backend/tests/test_p2_4_utc_datetimes.py`). |
| `P2-5` | `03e2a96` | Added optional `VTW_ADVERTISED_HOST` and `VTW_ADVERTISED_URL` (`VTW_ADVERTISED_CONTROLLER_URL`) in `Settings` (`config.py`), `X-Forwarded-Host`/`X-Forwarded-Proto` handling in `api/devices.py`, validated IPv4 LAN detection (`detect_lan_ip`) and additive `warnings` in `DeviceManager.provision_device`, keeping `VTW_MQTT_HOST` intact for the controller's own MQTT connection (`central_controller/backend/tests/test_p2_5_provisioning_addresses.py`). |
| `P2-1` | `883d28f` | Implemented Plan-Gated unified command/recording/session state machine with shared `threading.RLock`, persist-before-publish in `CommunicationManager.send_command`, timeout of `acknowledged` commands and cascade to recordings/sessions, immutable terminal states, edit blocking across all active recording states, cross-session device occupancy checks, and empty-session guard in `SessionRepository.reconcile_session_status` (`central_controller/backend/tests/test_p2_1_state_machine.py`). |
| `P2-2` | `f6fef43` | Implemented Plan-Gated reconnect reconciliation: added `RecordingStopIntentORM` (`recording_stop_intents` table, additive via `create_all`), `VTW_RECONCILE_GRACE_SECONDS` (`reconcile_grace_seconds=5`), top-level `active_recording_id`/`active_session_id` in `ReceiverAgent._heartbeat_loop` (with `metrics.active_recording_id` fallback), stop-intent preservation across offline/timeout/disconnect, stale-row closing after grace period with future-scheduled recording protection, and stop-intent cleanup upon post-reconnect confirmation (`integration_tests/test_p2_2_reconnect_reconciliation.py`). |

### Verification Commands & Results

1. **Targeted per-task verification:**
   - `P1-1`: `.\.venv\Scripts\python.exe -m pytest central_controller/backend/tests/test_p1_1_upload_failure_recovery.py -v` → **2 passed**; `integration_tests/test_schemas_and_security.py` → **4 passed**.
   - `P1-2`: `.\.venv\Scripts\python.exe -m pytest central_controller/backend/tests/test_p1_2_storage_collision_and_placeholders.py central_controller/backend/tests/test_p1_1_upload_failure_recovery.py -v` → **4 passed**.
   - `P1-3`: `.\.venv\Scripts\python.exe -m pytest integration_tests/test_p1_3_upload_error_independence.py -v` → **3 passed** (re-verified `3 passed in 13.31s` after `bbf5f02` alignment).
   - `P2-4`: `.\.venv\Scripts\python.exe -m pytest central_controller/backend/tests/test_p2_4_utc_datetimes.py -v` → **2 passed**, plus read-only verification against `central_controller/data/controller.db.bak-p2-4` confirming pre-existing `users`, `recording_sessions`, and `processing_runs` rows deserialize with `+00:00`.
   - `P2-5`: `.\.venv\Scripts\python.exe -m pytest central_controller/backend/tests/test_p2_5_provisioning_addresses.py -v` → **4 passed**.
   - `P2-1`: `.\.venv\Scripts\python.exe -m pytest central_controller/backend/tests/test_p2_1_state_machine.py integration_tests/test_schema_distribution_and_timeouts.py -v` → **7 passed**.
   - `P2-2`: `.\.venv\Scripts\python.exe -m pytest integration_tests/test_p2_2_reconnect_reconciliation.py central_controller/backend/tests/test_p2_1_state_machine.py -v` → **9 passed**.
2. **Batch-end protected-file audit:**
   - Command: `git diff --name-only f23d72d..HEAD`
   - Result: **20 modified/added files**, **0 protected files** touched.
3. **Batch-end full test suite (post all Batch 1 commits):**
   - Command: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests integration_tests central_controller/backend/tests -v`
   - Result: **58 passed, 1 warning in 174.22s (0:02:54)** (`12` receiver agent + `21` integration + `10` golden + `15` new backend unit tests; 1 pre-existing Starlette `TestClient` `httpx` deprecation warning).

### Golden Regression Check Status
- **Exact match confirmed:** All 10 tests in `central_controller/backend/tests/golden/test_golden_baselines.py` passed after all Batch 1 commits.

### Approved Gated Exceptions Applied So Far
- **None** (no files in the Protected Files Manifest were modified).

### Skipped Tasks, Discrepancies & Notes for Next Batch (Batch 2)
- **Local SQLite backup & running server note:** `central_controller/data/controller.db` was backed up via SQLite online backup to `central_controller/data/controller.db.bak-p2-4` before `P2-4` edits. Note that an existing backend process (`PID 5192`, started prior to Batch 1) was observed running locally against `central_controller/data/controller.db`; restart that server process when convenient so it loads the new `recording_stop_intents` table (`create_tables()`) and Batch 1 changes.
- **Note on `test_p1_3_upload_error_independence.py` (`bbf5f02`):** Step 3 of `test_p1_3_backend_treats_upload_error_and_legacy_upload_failed_as_activity_only` originally dispatched a genuine `"error"` event against a `"Stopped"` recording; after `P2-1` enforced that terminal `"Stopped"` recordings cannot be overwritten by late events, the test was updated to check genuine capture `"error"` on an active `"Recording"` row while verifying terminal `"Stopped"` rows remain `"Stopped"`.
- **Skipped/deferred by batch scope:** Remaining Phase 1 (`P1-4`–`P1-10`) and Phase 2 (`P2-3`, `P2-6`, `P2-7`) items await Batch 2+ assignment (note Plan Gate applies to `P1-4`, `P1-10`, `P2-3`, and Gated Exception approval applies to `P2-6`).
