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

---

## Batch 2: Receiver Agent Reliability, Command Worker, Upload Recovery & UI Lifecycle (Completed)

Executed tasks: **`P1-4`, `P1-5`, `P3-1`, `P3-4`, `P3-5`, `P3-6`**.

Protected-file & symbol audit (`git diff --name-only fa73908..HEAD`):
- **14 modified/added files** (all under `receiver_agent/agent/` and `receiver_agent/tests/`).
- **ZERO edits** to any backend files (`processing/pipeline_a/`, `processing/pipeline_b/`, `processing/shared/`, `processing_manager.py`), `wifi_reader.py`, or `data_validator.py`.
- `receiver_agent/agent/local_storage.py`: row serialization in `write_record` strictly unchanged (`test_acquisition_baseline.py` byte-for-byte SHA-256 match confirmed).
- `receiver_agent/agent/device_info.py`: `synchronized_now` and clock offset calculation formulas strictly unchanged.
- `receiver_agent/agent/network_scanner.py`: **Approved Gated Exception (`P3-5`)** applied to `get_mac_address` caching only (`WindowsPyWiFiScanner.get_mac_address` and `LinuxWiFiScanner.get_mac_address`); `normalize_bssid`, `normalize_frequency_mhz`, `derive_channel_and_band`, RSSI extraction/conversion, and ordering remain completely untouched.

### Completed Tasks & Commits

| Task ID | Commit(s) | Summary |
|---|---|---|
| `P1-4` | `5f8718c` | Implemented Plan-Gated JSON disk journaling (`RSSI.json.journal.tmp`), independent per-format finalization with error reporting (`finalize_errors` / `status="Error"`), startup `LocalStorageManager.recover_orphaned_recordings()` dropping only incomplete final lines, cleaning 0-row `.tmp`/`.journal.tmp` artifacts without enqueueing empty files, marking `recovered: True` idempotently, and enqueueing recovered files once in `ReceiverAgent.start()` (`receiver_agent/tests/test_p1_4_crash_recovery.py`). |
| `P1-5` | `728a3ea` | Added corrupt `pending_uploads.json` backup + metadata rebuild (`_backup_corrupt_manifest`, `_rebuild_upload_queue_from_metadata`), upload queue deduplication by `(session_id, recording_id, filename)` respecting archived completions, and `has_existing_recording_output` guard in `RecordingManager.start_recording` refusing duplicate starts that would overwrite completed outputs (`receiver_agent/tests/test_p1_5_manifest_and_idempotency.py`). |
| `P3-1` | `ae4fc49` | Implemented Plan-Gated single ordered FIFO command worker (`vtw-cmd-worker`) with bounded `OrderedDict` (max 512) duplicate-command tracking, self-join-safe worker shutdown, non-blocking MQTT `_handle_command`, and `RecordingManager.stop_recording(..., timeout=15.0)` returning `confirmed=False, timed_out=True` if thread remains alive so `ack` reports `failed` instead of `executed` (`receiver_agent/tests/test_p3_1_command_worker.py`). |
| `P3-4` | `6d00664` | Classified HTTP upload errors in `FileUploader` (`401`/`403`/init `400`/`422` paused as `failed` with corrective messages and manual retry via `retry_now()`, `409`/`400`/`404` chunk and `422`/`409`/`404` complete triggering automatic re-init), archived completed uploads to `completed_uploads.json` while preserving `get_upload_summary()` counts, and deleted local files only after server-confirmed completion (`receiver_agent/tests/test_p3_4_upload_recovery.py`). |
| `P3-5` | `4dac251` | Applied Plan-Gated + Approved Gated Exception MAC TTL caching (`60.0s` for both success and failure in `WindowsPyWiFiScanner.get_mac_address` and `LinuxWiFiScanner.get_mac_address`), in-memory `get_upload_summary(cached=True)` and cached `get_ui_snapshot()` serving snapshots without disk or `netsh` polling, cancellable `ReceiverAgent.start()` with rollback on failure/cancellation, and non-blocking off-UI-thread `gui.py` start/stop/close synchronization via thread-safe `_ui_queue` (`receiver_agent/tests/test_p3_5_polling_and_races.py`). |
| `P3-6` | `38f1101`, `7c13506` | Added periodic idle-only clock resync (`DeviceInfo.resync_if_idle` + `allow_clock_update` callback preserving zero-arg `sync_clock` signature), `local` clock fallback warning logs, `0o600` atomic `AgentConfig.to_file` persistence, default-masked `device_token` (`show="•"`) in `gui.py`, and actionable Arabic status messages for recording errors, upload errors/retries, local clock warnings, and startup recovery (`receiver_agent/tests/test_p3_6_clock_secrets_status.py`). |

### Verification Commands & Results

1. **Targeted per-task verification:**
   - `P1-4`: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests/test_p1_4_crash_recovery.py receiver_agent/tests/test_acquisition_baseline.py receiver_agent/tests/test_receiver_agent.py -v` → **17 passed in 1.61s**.
   - `P1-5`: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests/test_p1_5_manifest_and_idempotency.py receiver_agent/tests/test_p1_4_crash_recovery.py receiver_agent/tests/test_acquisition_baseline.py receiver_agent/tests/test_receiver_agent.py -v` → **20 passed in 1.53s**.
   - `P3-1`: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests/test_p3_1_command_worker.py receiver_agent/tests/test_acquisition_baseline.py receiver_agent/tests/test_receiver_agent.py integration_tests/test_schema_distribution_and_timeouts.py -v` → **17 passed in 7.62s**.
   - `P3-4`: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests/test_p3_4_upload_recovery.py receiver_agent/tests/test_p1_5_manifest_and_idempotency.py receiver_agent/tests/test_p1_4_crash_recovery.py receiver_agent/tests/test_acquisition_baseline.py receiver_agent/tests/test_receiver_agent.py integration_tests/test_p1_3_upload_error_independence.py -v` → **27 passed in 21.69s**.
   - `P3-5`: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests/test_p3_5_polling_and_races.py receiver_agent/tests/test_acquisition_baseline.py receiver_agent/tests/test_receiver_agent.py -v` → **17 passed in 1.64s**.
   - `P3-6` (+ `sync_clock` signature alignment `7c13506`): `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests -v` → **36 passed in 11.74s**.
2. **Batch-end protected-file audit:**
   - Command: `git diff --name-only fa73908..HEAD`
   - Result: **14 modified/added files** (only authorized Receiver Agent files and tests; `network_scanner.py` touched strictly under approved `P3-5` Gated Exception).
3. **Batch-end full test suite (post all Batch 2 commits):**
   - Command: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests integration_tests central_controller/backend/tests -v`
   - Result: **82 passed, 1 warning in 191.93s (0:03:11)** (`36` receiver agent + `21` integration + `10` golden + `15` backend unit tests; 1 pre-existing Starlette `TestClient` `httpx` deprecation warning).

### Golden Regression Check Status
- **Exact match confirmed:** All 10 tests in `central_controller/backend/tests/golden/test_golden_baselines.py` passed after all Batch 2 commits, and `receiver_agent/tests/test_acquisition_baseline.py` confirmed byte-for-byte identical CSV/JSON/JSONL output.

### Approved Gated Exceptions Applied So Far
- **`P3-5` (`receiver_agent/agent/network_scanner.py`):** Approved caching of both MAC lookup successes and failures (`60.0s` TTL with `time.monotonic()` and `threading.Lock`) inside `WindowsPyWiFiScanner.get_mac_address` (with `timeout=2.0` on `netsh`) and `LinuxWiFiScanner.get_mac_address`. All RSSI/BSSID/frequency/channel extraction, conversion, and ordering logic remain untouched.

### Skipped Tasks, Discrepancies & Notes for Next Batch (Batch 3)
- **Batch 2 scope complete:** All assigned tasks (`P1-4`, `P1-5`, `P3-1`, `P3-4`, `P3-5`, `P3-6`) passed with zero skipped tests or discrepancies.
- **Note on `P3-2` & `P3-3`:** `P3-2` (scan failure retries & scan locking in `recording_manager.py` / `network_scanner.py`) and `P3-3` (Linux `nmcli` colon-SSID parsing in `network_scanner.py`) remain pending for a future batch and both require **Gated Exception** approval before touching `network_scanner.py`.
- **Remaining backlog:** Phase 1 backend/frontend (`P1-6`–`P1-10`), Phase 2 (`P2-3`, `P2-6`, `P2-7`), Phase 3 (`P3-2`, `P3-3`), and Phases 4–7 await subsequent batches (remember Plan Gates for `P1-10`, `P2-3`, and Gated Exceptions for `P2-6`, `P3-2`, `P3-3`, `P5-1`, `P5-2`).

---

## Batch 3: Frontend Reliability, UI/UX Elevation & Side-by-Side Comparison (Completed)

Executed tasks: **`P1-9`, `P4-1`, `P4-2`, `P4-3`, `P4-4`, `P6-2`**.

Scope & protected-symbol audit (`git diff --name-only 6623f78..HEAD` before `IMPLEMENTATION_STATUS.md` update):
- **33 modified/added files**, **100% strictly under `central_controller/frontend/`** (`ZERO` edits to Python backend or `receiver_agent/` files).
- **Protected frontend symbols verified untouched:** `canonicalDeviceId`, `extractExperimentDevices`, `buildScopedDevices` in `central_controller/frontend/src/pages/ProcessingPage.jsx` and `autoFillFromExperiment` in `central_controller/frontend/src/components/processing/ConfigConfigurator.jsx` remain completely unaltered.

### Completed Tasks & Commits

| Task ID | Commit | Summary |
|---|---|---|
| `P1-9` | `d55aea2` | Moved `offline_tracking` `useMemo` (`offlinePoints` / `groupedTracks`) above all conditional returns in `PipelineBResults` (`central_controller/frontend/src/components/processing/PipelineBResults.jsx`) and added `PageErrorBoundary` (`central_controller/frontend/src/components/PageErrorBoundary.jsx`) with retry and route-reset support in `App.jsx` (`central_controller/frontend/tests/p1_9_offline_tracking_and_error_boundary.test.mjs`). |
| `P4-1` | `ad33a9e` | Formatted FastAPI array/object validation errors (`formatApiError`, never `[object Object]`) and shared 401 handling (`notifyUnauthorized`) across `apiRequest`, `fetchAuthorizedBlobUrl`, and `downloadAuthorizedFile` in `api/client.js`; stopped WebSocket reconnect loops on `1008`/401 (including handshake check via `/api/auth/me`) and added `reconnectCount` page refetches in `useWebSocket.js`, `App.jsx`, `ProcessingPage.jsx`, `SessionsPage.jsx`, `StoragePage.jsx`, and `AuditPage.jsx`; caught download rejections in `AuthorizedMedia.jsx` and `ProcessingPage.jsx` (`central_controller/frontend/tests/p4_1_errors_downloads_reconnect.test.mjs`). |
| `P4-2` | `c5c6b1d` | Preserved dirty drafts on scan/background schema refreshes in `NetworksPage.jsx` and `SchemaDesignerPage.jsx`, guarded out-of-order device/recording responses with monotonic request IDs, surfaced 15s scan timeout errors, refreshed device network caches when opening/toggling session receivers, respected stopping/terminal recording states on `recording_progress`, and added backdrop-drag/disable + dirty-discard confirmation across `Modal.jsx`, `SessionsPage.jsx`, `NetworksPage.jsx`, and `SchemaDesignerPage.jsx` (`central_controller/frontend/tests/p4_2_drafts_races_and_modals.test.mjs`). |
| `P4-3` | `ca3d836` | Added `DraftNumberInput` and `DraftFloatListInput` in `ConfigConfigurator.jsx` to preserve partial numeric (`-105`, decimals, empty) and comma-separated float list drafts without snapping to `0` or stripping separators, and added non-mutating Arabic preflight readiness checks (`central_controller/frontend/src/components/processing/preflight.js`) for missing CSV, missing columns, `status_ok` mismatches, and unpositioned `[0, 0]`/missing devices in `ProcessingPage.jsx` (`central_controller/frontend/tests/p4_3_config_inputs_and_preflight.test.mjs`). |
| `P4-4` | `318156b` | Extracted shared `LoadingState.jsx`, `SelectableCard.jsx`, and `PageToolbar.jsx` components; added dialog focus save/restore in `Modal.jsx`; unified Light/Dark CSS custom properties, button prominence, opaque sticky `thead th` / `.action-bar-sticky` layers (`z-index < modal-backdrop`), `dir="ltr"` `.mono` alignment for technical tokens, and responsive breakpoints (`375px`, `768px`, `1280px`) across `styles/theme.css`, `StatusBadge.jsx`, `AlertBanner.jsx`, `EmptyState.jsx`, `ConfirmModal.jsx`, and all pages (`central_controller/frontend/tests/p4_4_shared_components_and_accessibility.test.mjs`). |
| `P6-2` | `eb04163` | Extended `HeatmapCanvas.jsx` with exact `vmin`/`vmax`-bound Inferno colorbar scales (`showColorScale`, `colorScaleLabel`), and added synchronized `SideBySideComparisonViewer` in `PipelineBResults.jsx` (embedded in `localization_comparison` and toggleable inside `LocalizationViewer`) with `AbortController` + monotonic sequence guards, settled-pair playback timing, graceful bounds/single-side error handling, and shared `client.js` auth (`central_controller/frontend/tests/p6_2_side_by_side_comparison.test.mjs`). |

### Verification Commands & Results

1. **Frontend unit & component tests (Node 22 + React 18):**
   - Command: `node --test central_controller/frontend/tests/*.test.mjs`
   - Result: **19 passed, 0 failed in 2.15s** (covering `P1-9`, `P4-1`, `P4-2`, `P4-3`, `P4-4`, and `P6-2`).
2. **Production frontend build:**
   - Command: `npm.cmd run build` (inside `central_controller/frontend`)
   - Result: **Exited 0 in 3.47s** (`1608 modules transformed`, `dist/assets/index-BBYtMzQ8.css 21.35 kB`, `dist/assets/index-gHXwneK8.js 414.23 kB`).
3. **Headless browser responsive & theme verification (Edge Chromium via Playwright with mocked `/api/*` responses):**
   - Verified both `light` and `dark` themes across `375x812`, `768x1024`, and `1280x800` viewports across all 8 navigation pages: **0 horizontal overflow (`scrollWidth <= innerWidth`), 0 page errors**, opaque sticky `thead th` background and `z-index < 100` confirmed.
4. **Scope & protected-file audit:**
   - Command: `git diff --name-only 6623f78..HEAD`
   - Result: **33 files**, all under `central_controller/frontend/`; zero backend/agent or protected files touched.
5. **Batch-end full Python & golden test suite:**
   - Command: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests integration_tests central_controller/backend/tests -v`
   - Result: **82 passed, 1 warning in 296.93s (0:04:56)** (`36` receiver agent + `21` integration + `10` golden + `15` backend unit tests; 1 pre-existing Starlette `TestClient` `httpx` deprecation warning).

### Golden Regression Check Status
- **Exact match confirmed:** All 10 tests in `central_controller/backend/tests/golden/test_golden_baselines.py` passed after all Batch 3 commits, and `receiver_agent/tests/test_acquisition_baseline.py` confirmed byte-for-byte identical CSV/JSON/JSONL output.

### Approved Gated Exceptions Applied So Far
- **`P3-5` (`receiver_agent/agent/network_scanner.py`):** Applied in Batch 2 (`4dac251`); no new gated exceptions applied in Batch 3.

### Skipped Tasks, Discrepancies & Notes for Next Batch (Batch 4)
- **Batch 3 scope complete:** All assigned tasks (`P1-9`, `P4-1`, `P4-2`, `P4-3`, `P4-4`, `P6-2`) passed with zero skipped items or discrepancies.
- **Note on frontend test runner:** Added `node --test` tests under `central_controller/frontend/tests/` using Node 22 + existing `esbuild` (`vite` dependency) + `react-dom/client` with a lightweight DOM shim (`central_controller/frontend/tests/helpers/react_dom_harness.mjs`) so zero new npm packages were added to `package.json`.
- **Remaining backlog for Batch 4+:** Phase 1 (`P1-6`, `P1-7`, `P1-8`, `P1-10`), Phase 2 (`P2-3`, `P2-6`, `P2-7`), Phase 3 (`P3-2`, `P3-3`), Phase 5 (`P5-1`, `P5-2`, `P5-3`, `P5-4`), Phase 6 (`P6-1`), and Phase 7 (`P7-1`, `P7-2`). Remember Plan Gates for `P1-10` and `P2-3`, and Gated Exception approvals for `P2-6`, `P3-2`, `P3-3`, `P5-1`, and `P5-2`.

---

## Stage 3: Visual Design System, Offline Arabic Font & Frontend Localization (Completed)

Executed strictly under `central_controller/frontend/` (plus `IMPLEMENTATION_STATUS.md`), with **ZERO edits** to Python backend or `receiver_agent/` files.

- **Protected frontend symbols verified untouched:** `canonicalDeviceId`, `extractExperimentDevices`, `buildScopedDevices` in `central_controller/frontend/src/pages/ProcessingPage.jsx` and `autoFillFromExperiment` in `central_controller/frontend/src/components/processing/ConfigConfigurator.jsx` remain completely unaltered.
- **Approved Design Plan & Technical Safeguards Implemented:**
  1. **Offline local typography (`central_controller/frontend/package.json`, `src/main.jsx`, `index.html`):** Installed and bundled `@fontsource/ibm-plex-sans-arabic` (`5.3.1`, weights `400`–`700`, Arabic + Latin subsets) and `@fontsource/jetbrains-mono` (`5.3.1`, weights `400`–`700`, Latin subset) locally via Vite (`12` local `.woff2` assets emitted in `dist/assets/`), with zero external CDN or Google Fonts requests.
  2. **Visual focal-point hierarchy & WCAG contrast (`src/styles/theme.css`, `HeatmapCanvas.jsx`, `SonarCanvas.jsx`, `LineChartSvg.jsx`):** Evolved Light (`:root`) and Dark (`[data-theme="dark"]`) CSS variables with calm low-glare surfaces and high-contrast visualization stage tokens (`--viz-stage-bg`, `--viz-schematic-bg`, `--viz-heatmap-bg`, `--viz-tx-*`, `--viz-rx-*`, `--sonar-*`) plus `.viz-stage`, `.viz-canvas`, `.viz-controls`, and `.viz-legend`. Added `[data-theme]` `MutationObserver` and `document.fonts?.ready` redraw hooks in `HeatmapCanvas.jsx` and `SonarCanvas.jsx`.
  3. **Frontend-only Arabic localization layer (`central_controller/frontend/src/utils/arTranslator.js`):** Added `translateBackendMessage`, `translateStatus`, `translateStageName`, `translatePipelineName`, `translateMethodName`, `translateColumnHeader`, `translateFactKey`, `isolateLtr`, and `isolateTechnicalTokens` using Unicode LTR isolate marks (`\u2066...\u2069`) for interpolated technical identifiers (`device_id`, `BSSID`, `IP`, paths, negative `RSSI`, timestamps), exact unknown-message fallback, and display-only `DataTable` header translation without mutating row keys or backend Python strings.
  4. **Accessibility & responsive refinements:** Added `Tab`/`Shift+Tab` modal focus trapping alongside `Escape` handling and focus restoration in `Modal.jsx`, range slider `aria-label` attributes, `<PageToolbar>` consistency in `AuditPage.jsx`, and explicit `dir="ltr"` `.mono` formatting across pages and tables.

### Verification Commands & Results

1. **Frontend unit & component tests (Node 22 + React 18):**
   - Command: `node --test central_controller/frontend/tests/*.test.mjs`
   - Result: **25 passed, 0 failed in 2.21s** (all 19 existing `P1-9`/`P4-1`/`P4-2`/`P4-3`/`P4-4`/`P6-2` tests + 6 new Stage 3 tests in `central_controller/frontend/tests/stage3_localization_and_visuals.test.mjs`).
2. **Production frontend build & offline font verification:**
   - Command: `npm.cmd --prefix central_controller/frontend run build`
   - Result: **Exited 0 in 3.82s** (`1621 modules transformed`, `dist/assets/index-CkkGApgC.css 27.17 kB`, `dist/assets/index-BTsBMQgR.js 442.31 kB`, plus 12 `.woff2` local font assets in `dist/assets/` and 0 external CDN URLs).
3. **Headless browser audit (Edge Chromium via Playwright against built `dist/` with mocked `/api/*`):**
   - Verified `EXTERNAL_REQUESTS: []`, `LOADED_FONT_FAMILIES: ['IBM Plex Sans Arabic', 'JetBrains Mono']`, `OVERFLOW_REPORT: []` across `375x812`, `768x1024`, and `1280x800` viewports in both `light` and `dark` themes, opaque sticky `th` (`zIndex: 2`), `MODAL_KEYBOARD: {'opened': True, 'tab_trapped': True, 'closed_by_escape': True}`, `PAGE_ERRORS: []`, `CONSOLE_ERRORS: []`, and WCAG AA contrast ratios (`>= 5.02:1` across tested surfaces, buttons, muted text, and badges in both themes).

---

## Stage 4A: Analytical Features — Room Profiles, Post-Recording Quality Check & Live Ground Truth Click-to-Map Logger (Completed)

Protected-file & dependency audit (`git diff --name-only 1fef58a..HEAD`):
- **ZERO protected files modified:** No edits to `processing/pipeline_a/`, `processing/pipeline_b/`, `processing/shared/` (`data_loader.py`, `discovery.py`, `persistence.py`, `schemas.py`), or `receiver_agent/`.
- **Protected symbols verified untouched:** `get_heatmap_frame`, `start_run`, `retry_run` in `central_controller/backend/app/services/processing_manager.py`; `canonicalDeviceId`, `extractExperimentDevices`, `buildScopedDevices` in `central_controller/frontend/src/pages/ProcessingPage.jsx`; and `autoFillFromExperiment` in `central_controller/frontend/src/components/processing/ConfigConfigurator.jsx` remain completely unaltered.
- **Zero dependency lockfile drift:** No new third-party Python or npm packages added (`requirements.lock` and `package.json` unchanged).
- **Local DB backup:** Created clean SQLite online backup `central_controller/data/controller.db.bak-stage4a` (`PRAGMA integrity_check == ok`) before adding the standalone `room_profiles` table via `Base.metadata.create_all`.

### Completed Tasks & Atomic Commits

| Feature | Commit | Summary |
|---|---|---|
| **Reusable Room Profiles (`ملفات تعريف الغرف`)** | `0c47564` | Added standalone `RoomProfileORM` (`room_profiles` table via `create_all`), `RoomProfileRepository`, `RoomProfileManager`, Pydantic validation (`math.isfinite`, inclusive wall bounds `0 <= x <= room_length` and `0 <= y <= room_width`, optional validated presets), CRUD + duplicate `/api/room-profiles` endpoints with audit logging, and Room Profile UI inside both the Processing Config header and Room Geometry Editor (`ConfigConfigurator.jsx`, `ProcessingPage.jsx`, `tests/test_stage4a_room_profiles.py`, `frontend/tests/stage4a_room_profiles.test.mjs`). |
| **Post-Recording Quality Check (`فحص جودة بعد التسجيل`)** | `2aeb6b6` | Added standalone read-only `QualityCheckerService` (`central_controller/backend/app/services/quality_checker.py`) executing off the asyncio event loop (`asyncio.to_thread`) with `usecols` + vectorized pandas/numpy metrics (missing rate, consecutive stuck/repeated RSSI, weak/unstable links, Pipeline B `min_valid_links=18` readiness, Pipeline A vs B distinction), `GET /api/sessions/{session_id}/quality-check` and `GET /api/processing/experiments/{experiment_id}/quality-check`, and `QualityReportPanel.jsx` on `SessionsPage.jsx` and `ProcessingPage.jsx` (`tests/test_stage4a_quality_checker.py`, `frontend/tests/stage4a_quality_checker.test.mjs`). |
| **Live Ground Truth Click-to-Map Logger (`تسجيل الحقيقة المرجعية`)** | `7d6a90b` | Extended `HeatmapCanvas.jsx` with CSS-scaled/DPR-safe `clientPointToRoomCoords` and GT trajectory rendering, added `LiveGroundTruthLogger.jsx` on `SessionsPage.jsx` with `/api/time` UTC clock sync (`P2-4` compatible), person selector, undo/delete/clear, `ground_truth_service.py` dual-pipeline CSV export (`both`: `time,person,x,y,Start,ID,X,Y` with zero NaNs, last-wins `(Start, ID)` deduplication, and monotonic `time` per `person`, plus `pipeline_a` and `pipeline_b`), `POST /api/sessions/{session_id}/ground-truth`, `GET /api/processing/truth-files`, saved GT selection in `ProcessingPage.jsx`/`ConfigConfigurator.jsx`, and `P1-6` path-traversal + existence hardening in `ProcessingManager.save_ground_truth` (`tests/test_stage4a_ground_truth.py`, `frontend/tests/stage4a_ground_truth.test.mjs`). |

### Verification Commands & Results

1. **Targeted Stage 4A backend pytest suites:**
   - `.\.venv\Scripts\python.exe -m pytest central_controller/backend/tests/test_stage4a_room_profiles.py -v` → **3 passed in 10.28s**
   - `.\.venv\Scripts\python.exe -m pytest central_controller/backend/tests/test_stage4a_quality_checker.py -v` → **2 passed in 8.30s**
   - `.\.venv\Scripts\python.exe -m pytest central_controller/backend/tests/test_stage4a_ground_truth.py -v` → **2 passed in 11.53s**
2. **Frontend unit & component tests (Node 22 + React 18):**
   - Command: `node --test central_controller/frontend/tests/*.test.mjs`
   - Result: **29 passed, 0 failed in 2.23s** (25 existing tests + 4 new Stage 4A tests).
3. **Production frontend build:**
   - Command: `npm.cmd --prefix central_controller/frontend run build`
   - Result: **Exited 0 in 3.72s** (`1623 modules transformed`, `dist/assets/index-CkkGApgC.css 27.17 kB`, `dist/assets/index-B3vb0CJF.js 476.78 kB`).
4. **Stage 4A protected-file audit:**
   - Command: `git diff --name-only 1fef58a..HEAD`
   - Result: **23 modified/added files**, **0 protected files** or protected symbols modified.
5. **Full Python regression & golden baseline suite (post all Stage 4A commits):**
   - Command: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests integration_tests central_controller/backend/tests -v`
   - Result: **89 passed, 1 warning in 313.67s (0:05:13)** (`36` receiver agent + `21` integration + `10` golden baselines + `15` Batch 1 backend + `7` Stage 4A backend; 1 pre-existing Starlette `TestClient` `httpx` deprecation warning).

### Golden Regression Check Status
- **Exact match confirmed:** All 10 tests in `central_controller/backend/tests/golden/test_golden_baselines.py` passed after all Stage 4A commits.

### Notes for Next Stage
- Stage 4A implemented `P1-6` path-traversal & experiment/session existence validation on `ProcessingManager.save_ground_truth` and `GET /api/processing/truth-files` (while keeping protected `start_run`, `retry_run`, and `get_heatmap_frame` untouched). Remaining `P1-6` checks on `resolve_media_path` / `start_run` remain in the Phase 1 backlog alongside `P1-7`, `P1-8`, `P1-10`, `P2-3`, `P2-6`, `P2-7`, `P3-2`, `P3-3`, Phase 5, `P6-1`, and Phase 7.

---

## Stage 2: Interactive UX Elevation (Completed)

Built Stage 2 directly on top of Stage 3 RTL design tokens, Batch 3 (`P4-2`, `P4-3`) safeguards, and Stage 4A (`40bdc01`).

### Hard Guardrails Audit
- **Protected backend & agent files untouched:** Verified via `git diff --name-only 40bdc01..HEAD` — zero edits to `processing/pipeline_a/`, `processing/pipeline_b/` (`math_core.py`, `GeometryContext`, `engine.py`), `processing/shared/` (`data_loader.py`, `discovery.py`, `schemas.py`, `persistence.py`), `services/processing_manager.py`, or `receiver_agent/`.
- **Protected frontend symbols untouched:** Verified `canonicalDeviceId`, `extractExperimentDevices`, `buildScopedDevices` (`ProcessingPage.jsx`) and `autoFillFromExperiment` (`ConfigConfigurator.jsx`) remain 100% preserved.
- **Zero dependency lockfile drift:** `package.json` and `requirements.lock` unchanged.

### Completed Deliverables & Atomic Commits

| Deliverable | Commit | Summary |
|---|---|---|
| **Read-only Downsampled Signal Preview API** | `c5125f2` | Added standalone read-only `get_experiment_signal_preview(...)` (`central_controller/backend/app/services/signal_preview.py`) executing off the event loop (`await asyncio.to_thread`) in `central_controller/backend/app/api/processing.py` (`GET /api/processing/experiments/{experiment_id}/signal-preview`), using `usecols` + vectorized pandas `.dt.as_unit("ns")` aggregation, safe `experiment_id`/`tz`/`file_paths` validation, zero `NaN` in JSON, and pytest coverage (`tests/test_stage2_signal_preview.py`). |
| **D4 Visual Signal Timeline & D5 Progressive Config** | `1094566` | Created `SignalTimelineSelector.jsx` overlaying draggable/resizable `REF`, `EMPTY`, `PERSON` (Pipeline B) and `REF`, `ANALYZE` (Pipeline A) bands on the downsampled RSSI curve (with wall-clock UTC math, `AbortController` + monotonic request IDs, and exact `P4-3` draft commits), plus `configMetadata.js` & `ConfigConfigurator.jsx` progressive disclosure (`إعدادات متقدمة`), modified-from-default highlighting, count badges, and per-field reset buttons (`tests/stage2_timeline_and_config_ux.test.mjs`). |
| **D3 Drag-and-Drop Room Geometry Editor** | `459bf42` | Created pure frontend-only `geometryPreview.js` + `RoomGeometryEditor.jsx` with CSS-scaled/DPR-safe (`ctx.setTransform` guarded) pointer drag/drop clamped to `[0, room_length]` × `[0, room_width]`, keyboard nudging, two-way synced numeric inputs, frontend-only link coverage / uncovered-zone visualization, and `MutationObserver` / `document.fonts?.ready` theme-reactive redraws (`tests/stage2_room_geometry_editor.test.mjs`). |
| **D6 Grouped 21 Processing Stages** | `8f9ab96` | Added `PIPELINE_B_STAGE_GROUPS` (`البيانات`, `التحليل`, `التوطين`, `التتبع`, `التقرير`) and `PipelineBStageSelector` in `PipelineBResults.jsx` + wired in `ProcessingPage.jsx` keeping all 21 internal stage IDs, API payloads, and backend execution order 100% unchanged (`tests/stage2_grouped_stages.test.mjs`). |
| **D2 4-Step Session Creation Wizard & Inline Scan** | `875d6cb` | Converted new session creation (`editingId === null`) into a 4-step wizard (`البيانات والأجهزة` → `الشبكات والمسح` → `التوقيت والتخزين` → `المراجعة والإنشاء`) via `SessionsPage.jsx` and `SessionFormSections.jsx`, keeping Step 1 auto-selected network previews & `P4-2` dirty-draft/out-of-order response guards, adding inline per-device `مسح الشبكات` (`POST /api/devices/{id}/scan`, 15s timeout, dirty draft preservation on WebSocket `scan_results`), and keeping direct fast edit mode when `editingId !== null` (`tests/stage2_session_wizard.test.mjs`). |
| **D1 6-Stage Guided Journey Bar** | `24631d7` | Added `journeyState.js` + persistent `GuidedJourneyBar.jsx` (`الأجهزة ← الشبكات ← هندسة الغرفة ← التسجيل ← المعالجة ← النتائج`) in `App.jsx` wired with live `ProcessingPage` navigation intent & room-geometry readiness (`tests/stage2_journey_bar.test.mjs`). |

### Verification Commands & Results

1. **Targeted backend `signal-preview` pytest suite:**
   - Command: `.\.venv\Scripts\python.exe -m pytest central_controller/backend/tests/test_stage2_signal_preview.py -v`
   - Result: **3 passed, 1 warning in 4.96s** (pre-existing Starlette `TestClient` deprecation warning).
2. **Frontend unit & component tests (Node 22 + React 18):**
   - Command: `node --test central_controller/frontend/tests/*.test.mjs`
   - Result: **40 passed, 0 failed in 2.15s** (all prior suites + 5 new Stage 2 test files).
   - Sequential run (`node --test --test-concurrency=1 central_controller/frontend/tests/*.test.mjs`): **40 passed, 0 failed**.
3. **Production frontend build:**
   - Command: `npm.cmd --prefix central_controller/frontend run build`
   - Result: **Exited 0 in 2.71s** (`1630 modules transformed`, `dist/assets/index-CAjCdUV_.css 29.66 kB`, `dist/assets/index-C_supDOT.js 545.93 kB`, bundled local `@fontsource` `.woff`/`.woff2` fonts).
4. **Stage 2 protected-file audit:**
   - Command: `git diff --name-only 40bdc01..HEAD`
   - Result: **21 modified/added files** (plus this `IMPLEMENTATION_STATUS.md` update), **0 protected files** or protected symbols modified.
5. **Golden baseline regression suite (after all Stage 2 code commits):**
   - Command: `.\.venv\Scripts\python.exe -m pytest central_controller/backend/tests/golden -v`
   - Result: **10 passed in 103.33s (0:01:43)**.

### Golden Regression Check Status
- **Exact match confirmed:** All 10 tests in `central_controller/backend/tests/golden/test_golden_baselines.py` passed cleanly after all Stage 2 commits (`24631d7`).

---

## Stage 4A Post-Stage-2 Integration Refinements & DB Initialization (Completed)

Executed after Stage 2 (`15caf82`) to close integration gaps between Stage 4A and Stage 2, initialize `room_profiles` safely in the active local SQLite database, and enforce strict `file_path` allowlisting.

### Hard Guardrails Audit
- **Protected backend & agent files untouched:** Verified via `git diff --name-only 15caf82..HEAD` — zero edits to `processing/pipeline_a/`, `processing/pipeline_b/`, `processing/shared/` (`data_loader.py`, `discovery.py`, `persistence.py`, `schemas.py`), `services/processing_manager.py`, or `receiver_agent/`.
- **Protected frontend symbols untouched:** Verified `canonicalDeviceId`, `extractExperimentDevices`, `buildScopedDevices` (`ProcessingPage.jsx`) and `autoFillFromExperiment` (`ConfigConfigurator.jsx`) remain 100% unchanged.
- **Zero dependency lockfile drift:** `requirements.lock` and `package.json` unchanged.
- **WAL-safe SQLite online backup & table initialization:** Backed up `central_controller/data/controller.db` via `sqlite3.Connection.backup` to gitignored `central_controller/data/controller.db.bak-stage4a-sync` (`PRAGMA integrity_check == ok`), executed `DatabaseManager.create_tables()`, and confirmed `room_profiles` created alongside all 16 pre-existing tables with identical schemas and row counts (`PRAGMA integrity_check == ok`).

### Refinement Commits

| Feature | Commit | Summary |
|---|---|---|
| **Room Profiles × Stage 2 Geometry & Journey Sync** | `3761b0d` | Added Duplicate (`نسخ المحدد`) and Delete (`حذف المحدد`) controls directly inside the Geometry Editor toolbar in `ConfigConfigurator.jsx`, propagated Room Profile mutations from `ProcessingPage.jsx` via `onWorkflowDataChanged` to keep `GuidedJourneyBar` synchronized, and added frontend verification in `central_controller/frontend/tests/stage4a_room_profiles.test.mjs`. |
| **Quality Checker Strict Allowlist & `tz` Support** | `4d0c35a` | Added optional `tz` localization and strict `file_path` allowlisting against the experiment's discovered files in `QualityCheckerService` and `GET /api/processing/experiments/{experiment_id}/quality-check` (returning `400` for arbitrary/outside or empty selections and invalid `tz`/`experiment_id`), forwarded `tz` and `selectedFiles` from `ProcessingPage.jsx`, and added `test_quality_checker_file_path_allowlist_and_tz_parsing` + `stage4a_quality_checker.test.mjs` coverage. |
| **Live Ground Truth Recording Guard & Pipeline B Phase Alignment** | `12c2595` | Restricted `LiveGroundTruthLogger` click capture on `SessionsPage.jsx` strictly to active `Recording` status (disabling clicks in `Scheduled`/`Stopping`), added `tz` param on `GET /api/sessions/{session_id}/quality-check` plus optional `align_offset_seconds` / `align_reference_utc` phase alignment in `ground_truth_service.py` and `POST /api/sessions/{session_id}/ground-truth` for non-`:00` Pipeline B `person_start` grids, added profile refresh on `reconnectCount` and out-of-bounds marker warnings in `LiveGroundTruthLogger.jsx`, and added `test_ground_truth_phase_alignment_matches_non_zero_person_start` + `stage4a_ground_truth.test.mjs` coverage. |

### Verification Commands & Results

1. **Targeted Stage 4A backend pytest suites:**
   - Command: `.\.venv\Scripts\python.exe -m pytest central_controller/backend/tests/test_stage4a_room_profiles.py central_controller/backend/tests/test_stage4a_quality_checker.py central_controller/backend/tests/test_stage4a_ground_truth.py -v`
   - Result: **9 passed, 1 warning in 12.64s** (`3` Room Profiles + `3` Quality Checker + `3` Ground Truth).
2. **Frontend unit & component tests (Node 22 + React 18):**
   - Command: `node --test central_controller/frontend/tests/*.test.mjs`
   - Result: **43 passed, 0 failed in 2.07s** (all 40 prior tests + 3 new Stage 4A refinement tests).
3. **Production frontend build:**
   - Command: `npm.cmd --prefix central_controller/frontend run build`
   - Result: **Exited 0 in 2.61s** (`1630 modules transformed`, `dist/assets/index-CAjCdUV_.css 29.66 kB`, `dist/assets/index-DrvZFQZU.js 548.01 kB`).
4. **Full Python regression & golden baseline suite (post all code edits):**
   - Command: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests integration_tests central_controller/backend/tests -v`
   - Result: **94 passed, 1 warning in 218.86s (0:03:38)** (`36` receiver agent + `21` integration + `10` golden baselines + `15` Batch 1 backend + `3` Stage 2 + `9` Stage 4A; 1 pre-existing Starlette `TestClient` `httpx` deprecation warning).
5. **Protected-file audit:**
   - Command: `git diff --name-only 15caf82..HEAD` (pre-doc commit)
   - Result: **13 modified/added files**, **0 protected files** or protected symbols modified.

---

## Batch 4: Security, Performance & Device Health (Completed)

Executed tasks: **`P1-6` (remaining paths), `P1-8`, `P1-10` (Plan-Gated + 3 safeguards), `P5-3`, `P5-4`, `P6-1`** (deferring `P7-2` final docs/release pass to Stage 4B).

### Hard Guardrails Audit
- **Protected algorithm & agent files untouched:** Verified via `git diff --name-only 8aca977..HEAD` (`33` code/test files before this status update) — zero edits to `processing/pipeline_a/`, `processing/pipeline_b/`, `processing/shared/` (`data_loader.py`, `discovery.py`, `persistence.py`, `schemas.py`), `receiver_agent/agent/device_info.py`, `network_scanner.py`, `wifi_reader.py`, `data_validator.py`, `requirements.lock`, or `package.json`.
- **Protected symbols untouched:** Confirmed zero modifications to `ProcessingManager.start_run`, `ProcessingManager.retry_run`, `ProcessingManager.get_heatmap_frame`, `ProcessingPage.jsx` (`canonicalDeviceId`, `extractExperimentDevices`, `buildScopedDevices`), `ConfigConfigurator.jsx` (`autoFillFromExperiment`), and `local_storage.py:write_record` CSV/JSONL/journal row serialization.

### Completed Tasks & Atomic Commits

| Task ID | Commit(s) | Summary |
|---|---|---|
| `P1-6` | `d2e09d4` | Added `_validate_single_segment` & `_resolve_run_dir` in `processing_manager.py`; hardened `get_experiment_preview`, `delete_uploaded_dataset`, `resolve_media_path`, and `build_export_bundle` (`bundle`/`json`/`report` allowlist) with `403`/`400`/`404` mappings in `api/processing.py`; hardened `storage_manager.browse_files` and `/api/storage/download-path` (`central_controller/backend/tests/test_p1_6_path_traversal.py`). |
| `P1-8` | `8a9f40d` | Added per-path locking (`_get_cred_lock`), strict fail-loudly corrupt file preservation (`_read_mqtt_credentials_locked`), and atomic temp+fsync+`0o600`+`os.replace` writes (`_write_mqtt_credentials_atomic_locked`) across controller/device MQTT credential operations in `device_manager.py` (`central_controller/backend/tests/test_p1_8_mqtt_credentials_lock.py`). |
| `P1-10` | `55547ea`, `e9d345b` | Removed `?token=` from REST bearer auth (`security.py`), added `LoginAttemptThrottler` (`OrderedDict` expiry pruning + `max_keys=4096`) and serialized initial admin setup (`api/auth.py`, `main.py`), gated `allow_credentials` on non-wildcard CORS (`main.py`), installed `TokenRedactionFilter` on root/uvicorn loggers (`logging_config.py` + `lifespan`, redacting `record.msg` and `%`-formatted `record.args`), added active-user check & 5s-timeout first-frame `{type:"auth", token}` auth on `/ws` (`websocket_manager.py`, `api/ws.py`), and updated `useWebSocket.js` (`central_controller/backend/tests/test_p1_10_auth_hardening.py`, `p4_1_errors_downloads_reconnect.test.mjs`). |
| `P5-3` | `692920c` | Added 30s HMAC-keyed `verify_device_token` cache with immediate invalidation on provision/unregister (`device_manager.py`), 0.75s throttled chunk progress broadcasts (`upload_manager.py`), SQL `func.count` queries for `/api/dashboard/summary` (`api/audit.py`), bounded concurrent WS broadcasts with 1.5s slow-client timeout (`websocket_manager.py`), and in-place row patching on `StoragePage.jsx` (`central_controller/backend/tests/test_p5_3_load_reduction.py`, `p5_3_storage_patch.test.mjs`). |
| `P5-4` | `7ac8376` | Replaced `RecordingWriterSession._json_records` buffering with `_stream_ndjson_to_json_array` in `receiver_agent/agent/local_storage.py` (preserving byte-exact parity with `test_acquisition_baseline.py` and crash recovery), added `max_dataset_files` (`config.py`) + `_save_dataset_entries`/`save_ground_truth_file` (`processing_manager.py`), and streamed `/api/processing/datasets-upload` & `/api/processing/truth-upload` in 64 KB chunks returning HTTP `413` on size/count overflow (`api/processing.py`, `test_p5_4_streaming_json.py`, `test_p5_4_upload_limits.py`). |
| `P6-1` | `d1d8d36` | Emitted optional `metrics.upload_queue` counts and `metrics.last_upload_error` in `ReceiverAgent._heartbeat_loop` (`receiver_agent/agent/agent.py`), added upload error translations (`arTranslator.js`), added shared `deviceHealth.js` helpers returning `"غير متاح"` for older agents lacking optional fields, wired `liveUploadEvent` into `SessionsPage.jsx` (`App.jsx`), and surfaced queue counts, clock source, disk free space, upload errors, and per-recording upload progress in `DevicesPage.jsx` and `SessionsPage.jsx` (`test_p6_1_receiver_health.py`, `p6_1_device_health.test.mjs`). |

### Verification Commands & Results (Post Final Code Edit `e9d345b`)

1. **Protected-file & symbol diff audit (`8aca977..HEAD`):**
   - Command: `git diff --name-only 8aca977..HEAD`
   - Result: **33 modified/added files**, **0 protected files** or protected symbols modified.
2. **Frontend unit & component tests (Node 22 + React 18):**
   - Command: `node --test central_controller/frontend/tests/*.test.mjs`
   - Result: **47 passed, 0 failed in 2.16s** (`2162.79 ms`; includes `p5_3_storage_patch.test.mjs` and `p6_1_device_health.test.mjs`).
3. **Production frontend build:**
   - Command: `npm.cmd --prefix central_controller/frontend run build`
   - Result: **Exited 0 in 2.27s** (`1631 modules transformed`, `dist/assets/index-CAjCdUV_.css 29.66 kB`, `dist/assets/index-CR4GC_zF.js 556.93 kB`).
4. **Full Python regression & golden baseline suite:**
   - Command: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests integration_tests central_controller/backend/tests -v`
   - Result: **108 passed, 1 warning in 214.87s (0:03:34)** (`39` receiver agent + `21` integration + `10` golden baselines + `38` controller backend; 1 pre-existing Starlette `TestClient` `httpx` deprecation warning).

### Golden Regression Check Status
- **Exact match confirmed:** All 10 tests in `central_controller/backend/tests/golden/test_golden_baselines.py` and `receiver_agent/tests/test_acquisition_baseline.py` passed after all Batch 4 edits (`e9d345b`).

### Handoff Notes for Stage 4B (+ `P7-2`)
- Executed in Stage 4B (`f01b087`) and `P7-2` (`4bfcd23`) below.
- **Local untracked scratch/prompt file:** `vision-through-wifi-implementation-prompt.md` remains intentionally untracked in the repository root.

---

## Stage 4B & P7-2: Run Comparison, Offline Arabic PDF Report & Final Release Verification (Completed)

Executed strictly under `central_controller/frontend/` (Stage 4B, `f01b087`) and documentation / `.env.example` files (`P7-2`, `4bfcd23`).

### Hard Guardrails & Zero-Drift Audit (`git diff --name-only f23d72d..HEAD`)
- **Total files touched across `f23d72d..HEAD`:** `139` files.
- **Zero algorithm drift confirmed across V5, Original, and Improved pipelines:**
  - `central_controller/backend/app/processing/` (`pipeline_a/`, `pipeline_b/`, `shared/`): **ZERO lines modified**.
  - `receiver_agent/agent/wifi_reader.py`, `receiver_agent/agent/data_validator.py`: **ZERO lines modified**.
  - `receiver_agent/agent/local_storage.py` (`write_record`), `receiver_agent/agent/device_info.py` (`synchronized_now`): **unmodified**.
  - `ProcessingManager` (`start_run`, `retry_run`, `get_heatmap_frame`): **unmodified**.
  - `ProcessingPage.jsx` (`canonicalDeviceId`, `extractExperimentDevices`, `buildScopedDevices`) and `ConfigConfigurator.jsx` (`autoFillFromExperiment`): **unmodified**.
  - `central_controller/backend/requirements.lock`: **ZERO lines modified**; `central_controller/frontend/package.json`: unchanged in Stage 4B / `P7-2` (bundled only Stage 3 offline `@fontsource/ibm-plex-sans-arabic` & `@fontsource/jetbrains-mono` fonts).
- **Single Approved Gated Exception Across Entire Release:**
  - **`P3-5` (`receiver_agent/agent/network_scanner.py`):** Approved `60.0s` TTL caching of MAC lookup successes and failures inside `WindowsPyWiFiScanner.get_mac_address` and `LinuxWiFiScanner.get_mac_address` (`4dac251`), keeping RSSI/BSSID/frequency/channel extraction, conversion, and ordering strictly untouched.

### Completed Deliverables & Commits

| Deliverable | Commit | Summary |
|---|---|---|
| **Stage 4B: Run-to-Run Comparison & Offline Arabic PDF Report** | `f01b087` | Extracted `drawHeatmapScene` & `renderHeatmapSnapshot` (2× DPI offscreen snapshots with light-paper schematic vs preserved dark Inferno heatmap backdrop) in `HeatmapCanvas.jsx`; extracted shared playback, `AbortController`, monotonic sequence guards, and `SynchronizedHeatmapCard` into `SynchronizedHeatmapCompare.jsx` (reused by both `P6-2` `SideBySideComparisonViewer` in `PipelineBResults.jsx` and `RunComparisonViewer.jsx`); built `runComparisonUtils.js` & `RunComparisonViewer.jsx` (`3. مقارنة تشغيلين`) supporting config diff tables, metric deltas, cross-pipeline and mismatched-frame notices, and independent per-run room geometry; built `ReportPrintView.jsx` (`تقرير PDF عربي`) + `@media print` (`print-color-adjust: exact`) rules in `theme.css` using local bundled fonts, `P1-10` header-only media fetches (`fetchAuthorizedBlobUrl`), `Promise.allSettled` graceful quality/media resilience, static PNG heatmap snapshots over `tracking_gif`, and a prominent **«حدود الاستنتاج والقيود المنهجية»** section; verified in `stage4b_run_comparison.test.mjs` & `stage4b_pdf_report.test.mjs`. |
| **`P7-2`: Final Documentation & `.env.example` Release Pass** | `4bfcd23` | Updated `docs/PROTOCOL_CONTRACT.md`, `README.md`, `README_AR.md`, `central_controller/README.md`, `receiver_agent/README.md`, `central_controller/backend/.env.example`, and `receiver_agent/.env.example` covering `VTW_ADVERTISED_HOST`, `VTW_ADVERTISED_URL`, `VTW_RECONCILE_GRACE_SECONDS`, `VTW_MAX_DATASET_FILES`, `VTW_PROCESSING_RUNS_DIR`, `VTW_AGENT_CONFIG`, header-only REST auth, WebSocket first-frame auth, heartbeat health metrics (`upload_queue`, `last_upload_error`, `active_recording_id`), Room Profiles, Quality Check, Live Ground Truth Logger, Run Comparison, and Offline Arabic PDF Reporting. |

### Final Release Verification Commands & Results (Post `4bfcd23`)

1. **Project-wide protected-file & symbol audit:**
   - Command: `git diff --name-only f23d72d..HEAD` (plus targeted symbol diff check on `processing/`, `ProcessingManager`, `ProcessingPage.jsx`, `ConfigConfigurator.jsx`, `local_storage.py`, `device_info.py`, `wifi_reader.py`, `data_validator.py`, `network_scanner.py`, `requirements.lock`)
   - Result: **139 files modified/added since `f23d72d`**, **zero unauthorized edits** to protected algorithms/symbols; only approved `P3-5` Gated Exception in `network_scanner.py`.
2. **Frontend unit & component tests (Node 22 + React 18):**
   - Command: `node --test central_controller/frontend/tests/*.test.mjs`
   - Result: **53 passed, 0 failed in 2.03s** (`2029.88 ms`; includes all prior 47 tests + 6 new Stage 4B tests across `stage4b_run_comparison.test.mjs` and `stage4b_pdf_report.test.mjs`).
3. **Production frontend build (offline fonts verified):**
   - Command: `npm.cmd --prefix central_controller/frontend run build`
   - Result: **Exited 0 in 2.51s** (`1636 modules transformed`, `dist/assets/index-DK1saSs0.css 33.46 kB`, `dist/assets/index-hOBIFSQ6.js 630.16 kB`, plus 24 local `.woff`/`.woff2` `@fontsource` assets).
4. **Full Python regression & golden baseline suite:**
   - Command: `.\.venv\Scripts\python.exe -m pytest receiver_agent/tests integration_tests central_controller/backend/tests -v`
   - Result: **108 passed, 1 warning in 205.31s (0:03:25)** (`39` receiver agent including `test_acquisition_baseline.py` + `21` integration + `10` golden baselines in `test_golden_baselines.py` covering **V5**, **Original**, and **Improved** + `38` controller backend unit/security/Stage 4A suites; 1 pre-existing Starlette `TestClient` `httpx` deprecation warning).

### Final Release Status
- **Ready for Release:** Zero algorithm drift across **V5**, **Original**, and **Improved** localization pipelines; 100% pass across all 108 Python tests and 53 frontend tests; single approved Gated Exception (`P3-5` `network_scanner.py` `get_mac_address` MAC caching).



---

## Web UI/UX Redesign — Part 1: Engineering Design System, Global Shell, Slim Scrollbars, Tooltips, Dashboard & Devices (Completed)

Executed strictly under `central_controller/frontend/` (plus `IMPLEMENTATION_STATUS.md`), with **ZERO edits** to Python backend or `receiver_agent/` files.

### Scope & Protected-Symbol Audit
- **Modified/added code & test files:** 14 files strictly under `central_controller/frontend/` (`src/` and `tests/`).
- **Protected frontend symbols verified untouched:** `canonicalDeviceId`, `extractExperimentDevices`, `buildScopedDevices` (`ProcessingPage.jsx`, where only lines 1404–1414 run timestamp/duration BiDi isolation changed) and `autoFillFromExperiment` (`ConfigConfigurator.jsx`) remain 100% unaltered.
- **Preserved offline assets & print rules:** `@fontsource/ibm-plex-sans-arabic`, `@fontsource/jetbrains-mono`, visualization `--viz-*`/`--sonar-*` tokens, and all `@media print` / `.vtw-print-*` Arabic PDF rules in `theme.css` remain intact.

### Key Deliverables
1. **Design System, Slim Scrollbars & Global Shell (`theme.css`, `App.jsx`):**
   - Replaced card-heavy styling with restrained hairline surfaces, tighter radii (`5px`/`7px`/`10px`), zero glassmorphism (`backdrop-filter: blur` removed), flat architectural brand mark, and slim theme-aware scrollbars (`scrollbar-width: thin`, `7px` neutral `--scrollbar-thumb` in Light/Dark themes).
   - Tightened sidebar (`228px`), grouped navigation with hairline separators and left-accent active state, fixed low-contrast sidebar footer status pills via dedicated high-contrast dark-surface status tokens (`--sidebar-status-*`), flattened topbar (`48px`), moved page subtitles into `<InfoTooltip />`, and removed duplicate `تحديث` button from `DevicesPage`.
2. **Reusable Portal `<InfoTooltip />` (`src/components/InfoTooltip.jsx`):**
   - Hover, `:focus-visible`, and click-pinned accessible tooltip rendered into `document.body` via `createPortal` with `position: fixed`, RTL/viewport-clamped positioning, `Escape` dismissal, and scroll/resize tracking so popovers never clip inside `.table-wrap` or sticky bars.
3. **Single-Row Compact Journey Bar (`src/components/GuidedJourneyBar.jsx`):**
   - Consolidated into a single-line compact stepper (`44px` height on `1280x800`) moving missing-step prose into `<InfoTooltip />` and eliminating orphan wrapped `←` arrows.
4. **BiDi, Timestamp, Disk Size & Connection Semantics (`formatters.js`, `deviceHealth.js`, `arTranslator.js`, `ProcessingPage.jsx`):**
   - Switched `formatDateTime` (`YYYY-MM-DD HH:MM:SS`) and `formatTime` (`HH:MM:SS`) to deterministic 24-hour ASCII formats, isolated numeric tokens in `formatRelativeTime`, added `formatDiskMb` (`71868.6 MB` → `70.2 GB`), and removed stray `•` bullets.
   - Fixed the `Connection` semantic bug in `DashboardPage.jsx` and `DevicesPage.jsx` to derive connection status strictly from `d.online` (`Connected` / `Disconnected` → `متصل` / `غير متصل`) instead of surfacing `d.status === "Upload Complete"` under Connection.
5. **Part 1 English Table Headers, Dashboard & Devices (`DashboardPage.jsx`, `DevicesPage.jsx`, `DataTable.jsx`):**
   - Standardized table column headers in `DashboardPage.jsx`, `DevicesPage.jsx`, and `DataTable.jsx` (`formatEngineeringColumnHeader` while preserving all existing `arTranslator.js` exports).
   - Replaced 4+2 KPI cards on Dashboard with a unified 6-column `.kpi-strip` and a hairline `.event-stream`.
   - Compacted `DevicesPage` to fit 10 columns cleanly on `1280x800` desktop (`51px` row height, `scrollWidth === clientWidth === 1010px`) by replacing 6 stacked action buttons with inline `التفاصيل` + a `document.body` portal contextual `⋮` action menu (`role="menu"`).

### Verification Results
1. **Frontend unit & component tests:** `node --test central_controller/frontend/tests/*.test.mjs` → **59 passed, 0 failed** (including intentional updates to `p6_1_device_health.test.mjs` for 1-decimal GB formatting and `stage3_localization_and_visuals.test.mjs` for `DataTable` English headers, plus new `redesign_part1.test.mjs` tests).
2. **Production build:** `npm.cmd --prefix central_controller/frontend run build` → **Exited 0 in 2.57s** (`1637 modules transformed`, local `.woff`/`.woff2` fonts bundled).
3. **Headless Edge Chromium layout audit (built `dist/`, mocked `/api/*`, Light & Dark themes):** Confirmed single-row `GuidedJourneyBar` (`barHeight: 44px`, all 6 steps on `top: 72px`), `0` horizontal overflow on `1280x800`, `768x1024`, and `375x812` across Dashboard and Devices (`tableOverflow: false` on both), `DevicesPage` `rowH: 51px`, unclipped portal `<InfoTooltip />` & `⋮` menu (`document.body`), and high-contrast sidebar status badges.
