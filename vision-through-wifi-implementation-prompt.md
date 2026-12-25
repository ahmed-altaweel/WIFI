# Vision Through WiFi: Phased Implementation Prompt

> **Read first: algorithm inventory mismatch.** The protected set was named as *Original Localization*, *Multi-Resolution Grid Localization*, *Regularized Least Squares* and *Radio Tomographic Imaging (RTI)*. Only **Original Localization** was found in the inspected source. No implementation of the other three was found. The source does contain two other localization methods: **Improved multi-source localization** (Pipeline B) and **V5 joint localization** (Pipeline A). Do not treat either as one of the missing three, and do not implement the missing three. Search the full local repository and any notebooks (task P0-1), report the result to the owner, and protect everything listed in Section 2.

## 1. Role & Verified Architecture Map

You are a senior engineer improving an existing distributed Wi-Fi RSSI acquisition and localization system. Evolve it incrementally. Do not rewrite it or replace its frameworks.

**Path aliases used below**
- `BE` = `central_controller/backend/app`
- `FE` = `central_controller/frontend/src`
- `RA` = `receiver_agent/agent`

| Component | Stack | Boundary |
|---|---|---|
| Backend `BE/` | FastAPI, SQLAlchemy (SQLite default, PostgreSQL optional), Pydantic, paho-mqtt, embedded asyncio MQTT broker | REST `/api/*`, WebSocket `/ws`, MQTT `vtw/devices/{id}/*` |
| Standalone broker `central_controller/mqtt_broker/` | `broker.py` (near copy of `BE/mqtt/embedded_broker.py`), Mosquitto configs | Optional external broker |
| Website `FE/` | React 18, Vite 6, lucide-react, Arabic RTL UI, light/dark | Uses REST and WebSocket only |
| Device app `receiver_agent/` | Python, Tkinter GUI and headless mode, pywifi (Windows), nmcli/iw (Linux), httpx | MQTT for control, HTTP for upload and time |

There is one device application (the Receiver Agent), with Windows and Linux scanner adapters.

**Data flow:** Wi-Fi scan (`RA/network_scanner.py`) → target filtering (`RA/wifi_reader.py`) → schema shaping (`RA/data_validator.py`) → local CSV/JSON/JSONL (`RA/local_storage.py`) → chunked SHA-256 upload (`RA/file_uploader.py`, `BE/services/upload_manager.py`) → central storage (`BE/services/storage_manager.py`) → experiment discovery (`BE/processing/shared/discovery.py`) → loading (`data_loader.py`) → Pipeline A or B → stage JSON/NPZ/PNG → `FE/pages/ProcessingPage.jsx`.

**Uninspected / Missing Components** (inspect locally before changing dependent code)
- `receiver_agent/tests/` and `integration_tests/` (referenced in `README.md`, not provided)
- `wifi_localization_v5.ipynb`, `wifi_localization_analysis_and_tracking.ipynb`, `wifi_rssi_logger.py` (referenced as algorithm and format sources)
- Multi-Resolution Grid, Regularized Least Squares and RTI implementations (not found)
- Real measurement datasets, runtime `.env` files, the existing database and built executables

The findings below come from reading the source. Nothing was executed. Reproduce each defect with a failing test before fixing it. If it does not reproduce, record that and skip the fix.

## 2. Hard Constraints & Protected Files Manifest

### Protected Files Manifest (DO NOT MODIFY)

| File | Protected symbols |
|---|---|
| `central_controller/backend/app/processing/pipeline_b/math_core.py` | Entire file, including `GeometryContext`, `window_table`, `link_z`, `evidence`, `vectors`, `heat_from`, `refine`, `find_sources_original` (**Original Localization**), `proposed_heat`, `local_peaks`, `extract_improved`, `independent_links`, clustering, `build_tracks`, `OnlineTracker` |
| `central_controller/backend/app/processing/pipeline_b/engine.py` | `PipelineBExecutor`: `_resolve_run_config`, `execute` and all nested stages, including `st_original_loc`, `st_preprocessing`, `st_reference_analysis`, `_run_improved_variant`, `get_inputs`, `get_reliability`; `_save_localization_npz` |
| `central_controller/backend/app/processing/pipeline_a/engine.py` | Entire file: `bin_links`, `Detector`, `Tracks`, `joint_gain`, `joint`, `run_v5`, `compute_v5_heatmap`, `PipelineAExecutor` |
| `central_controller/backend/app/processing/shared/data_loader.py` | `parse_nb1_seconds`, `parse_nb2_as_time`, `load_experiment_raw_dataframe` |
| `central_controller/backend/app/processing/shared/schemas.py` | All defaults, parameter schemas, stage lists, `deep_merge`, timestamp parsers, `validate_pipeline_config` |
| `central_controller/backend/app/processing/shared/discovery.py` | `canonical_device_id`, `_parse_timestamps_series`, `inspect_csv_file`, grouping, BSSID→TX mapping and file ordering in `discover_experiments` |
| `central_controller/backend/app/processing/shared/persistence.py` | `json_safe`, `df_to_records`, `matrix_df_to_payload`, `save_stage_json` |
| `central_controller/backend/app/services/processing_manager.py` | Numerics in `get_heatmap_frame`; file and config assembly in `start_run` and `retry_run` |
| `central_controller/frontend/src/pages/ProcessingPage.jsx` | `canonicalDeviceId`, `extractExperimentDevices`, `buildScopedDevices` |
| `central_controller/frontend/src/components/processing/ConfigConfigurator.jsx` | `autoFillFromExperiment` calculations |
| `receiver_agent/agent/network_scanner.py` | `normalize_bssid`, `normalize_frequency_mhz`, `derive_channel_and_band`, RSSI extraction and conversion, ordering |
| `receiver_agent/agent/wifi_reader.py`, `data_validator.py` | `read_selected`, `build_record`, `_coerce_and_validate`, `_normalize_datetime` |
| `receiver_agent/agent/local_storage.py`, `device_info.py` | Row serialization in `write_record`; `synchronized_now` and clock offset calculation |

### Non-negotiable rules
1. Identical input data and configuration must give identical numerical outputs and output semantics.
2. Do not change equations, parameters, defaults, processing order, aggregation, timestamp conversion or missing-value handling.
3. A task may edit a protected file only where it says **Gated exception**. Get owner approval first, keep the listed symbols unchanged unless the task names them, and pass the golden tests.
4. Never put mock or simulated data into application workflows. Synthetic fixtures belong only in test folders.
5. Keep REST, MQTT, file-format and database contracts backward compatible. Upgrade the backend before agents; new fields are optional.
6. `DatabaseManager.create_tables` only creates missing tables. Any column or constraint change needs a tested, reversible migration and a database backup.
7. Keep the website's Arabic RTL identity. New user-facing strings are in Arabic.

## 3. Downstream Agent Operating Protocol

1. Execute one phase at a time, in order. Do not start the next phase until all current checks and the Phase 0 golden tests pass.
2. For each task: read the named code, write a failing test, make the smallest fix, run the tests, then commit.
3. At each checkpoint, confirm that the current agent still registers, records and uploads to the updated backend.
4. If the code differs from a task's description, stop that task and report it.
5. Report per phase: changes, commands run, results, skipped items and open questions.

## 4–5. Dependency-Ordered Implementation Phases

---

### Phase 0: Golden Baseline & Regression Harness
Change no production code in this phase.

#### P0-1 · Inventory and algorithm search · Critical
- **Target:** Whole repository; `docs/PROCESSING_PIPELINES.md`.
- **Why:** Three of the four named algorithms were not found, and tests and notebooks were not provided.
- **Change:** Search all files, notebooks and git history for multi-resolution grid, regularized least squares/ridge/Tikhonov, and RTI. List existing tests.
- **Expected & Dependencies:** A written inventory. Anything found is added to the manifest and to P0-3. Anything absent is reported to the owner.
- **Verify:** The report lists search terms, matches and existing test results.

#### P0-2 · Freeze the numerical environment · Critical
- **Target:** `central_controller/backend/requirements.txt`, new lock file.
- **Why:** Dependencies use `>=`, so library upgrades can change numerics or `format="mixed"` date parsing.
- **Change:** Record the Python version and exact installed versions in a lock file. Add `pytest` as a development dependency. Do not upgrade anything.
- **Expected & Dependencies:** Reproducible installs. Required by P0-3.
- **Verify:** A clean environment installs from the lock file and `pip freeze` matches it.

#### P0-3 · Golden tests for every localization method · Critical
- **Target:** New `central_controller/backend/tests/golden/`; `PipelineAExecutor`, `PipelineBExecutor`.
- **Why:** No regression evidence was provided.
- **Change:** Run both executors directly on copied real datasets (ask the owner; otherwise label fixtures synthetic). Include Notebook-native and Receiver Agent CSVs, missing readings, duplicates and multiple files. Pipeline B fixtures need enough links for `min_valid_links=18`. Snapshot loaded dataframes, stage JSON, `v5_arrays.npz`, `heatmap_Original.npz`, `heatmap_Improved.npz`, output CSVs and heatmap-frame responses. Cover Original, Improved (`local`, `nms`, `soft`, `excess`, `fresnel`) and V5. Ignore only runtime durations, run IDs, wall-clock metadata and absolute paths. Do not compare PNG bytes.
- **Expected & Dependencies:** Exact array and value equality, with NaN positions equal, on the frozen environment.
- **Verify:** Two clean runs match. A deliberate one-value perturbation makes the test fail.

#### P0-4 · Acquisition and upload baseline · High
- **Target:** New tests under `receiver_agent/tests/` and `integration_tests/`.
- **Why:** Upstream changes can alter algorithm inputs.
- **Change:** Use `ReceiverAgent(config, scanner_adapter=...)` with a fixed clock and a test-only adapter. Snapshot the CSV, JSON and JSONL bytes. Add one end-to-end test: register → start → stop → upload → discover.
- **Expected & Dependencies:** A baseline for Phases 1–3.
- **Verify:** `pytest` passes twice with identical outputs.

---

### Phase 1: Critical Bugs, Data Integrity & Security

#### P1-1 · Failed uploads roll back and stay stuck · Critical
- **Target:** `BE/services/upload_manager.py`: `complete_upload`, `init_upload`.
- **Why:** `ValueError` is raised inside `db.session()`, which rolls back the `Failed` status. The bad `.part` file also remains, so a resume reports full size, sends nothing and fails the checksum again.
- **Change:** Commit the failure, then raise after leaving the session. Delete or quarantine a mismatched part so the next init returns offset 0. Broadcast after commit.
- **Expected & Dependencies:** A corrupted upload recovers on retry. Response shapes are unchanged.
- **Verify:** Corrupt a staged chunk; completion returns 422, the database shows `Failed`, and the next agent attempt succeeds.

#### P1-2 · Stored files can overwrite each other · Critical
- **Target:** `BE/services/storage_manager.py`: `resolve_destination_path`, `validate_storage_config`; `upload_manager.py`: `complete_upload`.
- **Why:** Template C has no recording folder. A custom pattern without `{recording_id}` lets two recordings on one day replace each other through `os.replace`. Unknown placeholders also fail only at upload completion.
- **Change:** Never replace a file with a different checksum; add the recording ID as a suffix. Validate placeholders against the five supported names when the session is saved.
- **Expected & Dependencies:** No silent loss. Existing non-colliding paths are unchanged.
- **Verify:** Upload two recordings with the same Template C pattern; both files exist. `{bad}` is rejected with 400.

#### P1-3 · Upload errors mark good recordings as failed · Critical
- **Target:** `RA/agent.py`: `_handle_upload_status`; `BE/services/communication_manager.py`: `_handle_device_event`.
- **Why:** A transient upload retry publishes `event: "error"` with `recording_id`; the backend sets that recording and device to `Error`.
- **Change:** Publish a distinct `upload_error` event. The backend logs it as upload activity without changing recording status. It must also treat legacy `error` messages beginning `Upload failed` the same way.
- **Expected & Dependencies:** Capture status and upload status are independent. Deploy backend first.
- **Verify:** Force an upload failure after a successful recording; the recording stays `Stopped`.

#### P1-4 · Interrupted recordings are never recovered · Critical
- **Target:** `RA/local_storage.py`: `RecordingWriterSession`, `LocalStorageManager`; `RA/agent.py`: `start`; `RA/recording_manager.py`: `_run_loop`.
- **Why:** A crash leaves `.tmp` files that are never queued. JSON rows exist only in memory. A finalize error for one format skips queueing all formats, yet `recording_stopped` still reports success.
- **Change:** Journal JSON-only rows to disk. At startup, finalize orphaned recordings, mark metadata `recovered`, and queue them once. Drop only an incomplete last line. Finalize formats independently and report failures as `Error`.
- **Expected & Dependencies:** Captured rows survive restarts. Normal output bytes stay identical.
- **Verify:** Kill the process mid-recording for each format; restart and compare recovered rows. P0-4 passes.

#### P1-5 · Upload queue and repeat starts can destroy data · High
- **Target:** `RA/local_storage.py`: `load_upload_queue`, `enqueue_upload`; `RA/recording_manager.py`: `start_recording`.
- **Why:** An unreadable manifest is treated as empty and then overwritten. A repeated start after completion reopens the same folder and can replace `RSSI.csv`.
- **Change:** Back up a corrupt manifest and rebuild it from recording metadata. Deduplicate by session, recording and filename. Refuse to start a recording ID that already has output.
- **Expected & Dependencies:** Start is idempotent across restarts.
- **Verify:** Corrupt the manifest and replay a completed start; no file is lost or changed.

#### P1-6 · Server path traversal · High
- **Target:** `BE/services/processing_manager.py`: `resolve_media_path`, `save_ground_truth`, `start_run`.
- **Why:** `run_id` is not checked before path joining, so `..` can reach the data directory and its secrets. `experiment_id` can steer writes, and `ground_truth_path` accepts any server path.
- **Change:** Require an existing run and experiment. Confirm every resolved path stays inside its intended directory. Do not change run input assembly.
- **Expected & Dependencies:** Valid website requests behave as before.
- **Verify:** Encoded `..` and outside ground-truth paths return 4xx; golden tests pass.

#### P1-7 · MQTT identity and ownership are not enforced · High
- **Target:** `BE/mqtt/embedded_broker.py`: `_handle_client`; `central_controller/mqtt_broker/broker.py`: same; `communication_manager.py`: `_handle_command_ack`, `_handle_device_event`.
- **Why:** A device may use another client ID and disconnect it. ACKs and events are not checked against the owning device.
- **Change:** For device accounts require `client_id == device_id` (the agent already does this). Verify command and recording ownership. Allow only known ACK statuses. Cap packet size.
- **Expected & Dependencies:** Cross-device actions are rejected and logged.
- **Verify:** Integration tests with two devices attempt impersonation and foreign ACKs.

#### P1-8 · Credential file can be wiped or half-written · High
- **Target:** `BE/services/device_manager.py`: `_ensure_controller_mqtt_credentials`, `_sync_device_mqtt_credential`, `_remove_device_mqtt_credential`.
- **Why:** Unlocked read-modify-write; a parse error replaces all users with an empty list.
- **Change:** Add a lock and atomic replace. On corruption, preserve the file and fail loudly.
- **Expected & Dependencies:** Concurrent provisioning keeps all accounts.
- **Verify:** Provision 20 devices in parallel; test a corrupt file.

#### P1-9 · Results page crashes on offline tracking · Critical
- **Target:** `FE/components/processing/PipelineBResults.jsx`: `PipelineBResults`; `FE/App.jsx`.
- **Why:** `useMemo` is called inside the `offline_tracking` branch, violating the Rules of Hooks. There is no error boundary.
- **Change:** Move the hook above all conditional returns or into a child component. Add a page-level error boundary with a retry action.
- **Expected & Dependencies:** Switching stages never blanks the app.
- **Verify:** Switch repeatedly between every stage with a clean console.

#### P1-10 · Authentication hardening · High
- **Target:** `BE/core/security.py`: `extract_bearer_token`; `BE/api/auth.py`: `setup_initial_admin`, `login`; `BE/api/ws.py`; `BE/main.py`: `create_app`.
- **Why:** REST accepts `?token=`, setup can race, login is unthrottled, WebSocket skips the active-user check, and CORS combines `*` with credentials.
- **Change:** Accept REST tokens only in the header (check external scripts first). Serialize setup. Throttle failed logins. Check the user on WebSocket connect. Disable credentials for wildcard origins. Keep the token out of access logs.
- **Expected & Dependencies:** Website behavior is unchanged.
- **Verify:** Parallel setup creates one admin; query-token REST calls return 401; WebSocket still connects.

---

### Phase 2: Backend, API Contracts & Synchronization

#### P2-1 · Unified command, recording and session state machine · Critical
- **Target:** `BE/services/session_manager.py`: `start_session`, `stop_session`, `update_session`; `communication_manager.py`: `send_command`, `publish_prepared_command`, `sweep_command_timeouts`, `_handle_command_ack`, `_handle_device_event`; `session_repo.py`: `get_active_recording_for_device`.
- **Why:** A timed-out or unpublished start remains `Configuring` and is reused without sending a command. `acknowledged` never times out. `send_command` publishes before persisting, so a fast ACK can be lost. Sessions can stay active after failed starts.
- **Change:** Persist before publishing. Define allowed transitions. Timeout or failure updates recording and session. Retry creates a new dispatch. Late events cannot reopen terminal states. Block edits while any recording is active. Prevent one device being active in two sessions.
- **Expected & Dependencies:** No permanent `Configuring` or `Stopping`. Status names remain compatible.
- **Verify:** Test broker down, lost ACK, delayed ACK, duplicate start and double stop.

#### P2-2 · Reconnect reconciliation · High
- **Target:** `BE/services/device_manager.py`: `handle_heartbeat`, `handle_disconnect_event`; `stop_session`; `RA/agent.py`: `_heartbeat_loop`.
- **Why:** Offline stop marks the server row `Stopped` while the agent may keep recording. A missed stop event leaves it `Recording`.
- **Change:** Keep a pending-stop intent. Compare the heartbeat's `active_recording_id` with server rows; resend stop or close stale rows after a grace period.
- **Expected & Dependencies:** Server and agent converge after reconnect. Requires P2-1.
- **Verify:** Cut the network during start, recording and stop.

#### P2-3 · Upload validation, concurrency and event-loop blocking · High
- **Target:** `BE/api/uploads.py`; `upload_manager.py`: `init_upload`, `write_chunk`, `complete_upload`.
- **Why:** Format is unchecked, offset gaps are accepted, chunk bodies are unbounded, duplicate inits can race, and hashing or moving large files blocks async processing and heartbeats.
- **Change:** Validate format and checksum; reject oversized chunks and gaps with a response that lets the agent re-init; lock per upload key; run file work in a thread.
- **Expected & Dependencies:** Current agent chunking keeps working.
- **Verify:** Parallel uploads from several agents, including a large file, cause no false offline events.

#### P2-4 · Timestamps lose their UTC marker · High
- **Target:** `BE/database/models_orm.py` datetime columns; API serializers.
- **Why:** SQLite returns naive datetimes, so browsers read UTC values as local time.
- **Change:** Add a UTC-aware column type that reads existing naive values as UTC. Do not alter measurement files or pipeline parsing.
- **Expected & Dependencies:** API timestamps carry an offset on SQLite and PostgreSQL.
- **Verify:** Round-trip test; website time is correct in a non-UTC timezone; golden tests pass.

#### P2-5 · Provisioning advertises loopback addresses · High
- **Target:** `BE/api/devices.py`: `provision_device`; `device_manager.py`: `provision_device`; `BE/core/config.py`: `Settings`.
- **Why:** The Vite proxy rewrites the host to `127.0.0.1:8000`, and `mqtt_host` defaults to loopback.
- **Change:** Add optional `VTW_ADVERTISED_HOST`/URL settings, with validated LAN address detection and a warning. Keep `VTW_MQTT_HOST` for the controller's own connection.
- **Expected & Dependencies:** Remote receivers can use the provisioned JSON directly.
- **Verify:** Provision through the website and connect from a second machine.

#### P2-6 · Processing run lifecycle · High
- **Target:** `processing_manager.py`: `shutdown`, `_launch_worker`, `cancel_run`, `retry_run`, `start_run` validation; `BE/core/config.py`.
- **Why:** After restart, `Pending`/`Running` runs cannot be retried. An empty file selection means all files. Two workers share global pyplot settings. `start_backend.ps1` does not set the runs directory, so it resolves under `backend/data`.
- **Change:** Mark orphaned runs `Failed` at startup. Treat `None` as all files but reject `[]`. Serialize executor runs. Default the runs directory under `data_dir`, with a safe migration or fallback for old output. **Gated exception** applies to `start_run`.
- **Expected & Dependencies:** Runs are recoverable; numerics are unchanged.
- **Verify:** Restart mid-run and retry; old results still open; golden tests pass.

#### P2-7 · Device lifecycle, mappings and error contract · Medium
- **Target:** `device_manager.py`: `set_enabled`, `unregister_device`; `embedded_broker.py`; `network_repo.py`: `upsert_mapping`; API routers; `mqtt/broker_client.py`: `_handle_message`.
- **Why:** Removed credentials do not close live sessions; keepalive is ignored; disabled devices have no clear policy; swapping TX IDs returns 409; async handler exceptions are unobserved.
- **Change:** Close revoked sessions after the disconnect command is sent. Enforce keepalive. Define and document the disabled policy (keep pending uploads allowed). Apply TX selections atomically. Validate MQTT payload shapes, log handler failures and return consistent `{detail}` errors.
- **Expected & Dependencies:** Additive contract; supports P4-2.
- **Verify:** Tests for revocation, half-open sockets, TX swap and malformed payloads.

---

### Phase 3: Device Application

#### P3-1 · MQTT callback blocks during commands · High
- **Target:** `RA/agent.py`: `_handle_command`; `RA/recording_manager.py`: `stop_recording`.
- **Why:** Stop can block 15 s and refresh waits on HTTP/NTP in the network thread. Stop reports success even if the thread is alive.
- **Change:** Use one ordered command worker with bounded duplicate-command tracking. Report `executed` only after confirmation.
- **Expected & Dependencies:** Heartbeats continue during commands. Requires P2-1.
- **Verify:** Delay a scan and stop it; MQTT stays responsive.

#### P3-2 · Scan failures and concurrent scans · High
- **Target:** `RA/recording_manager.py`: `_run_loop`; `RA/network_scanner.py`: `NetworkScanner.discover_networks`.
- **Why:** One scanner exception ends the recording. Discovery and recording can use the adapter at once.
- **Change:** Lock scan access and reject manual scans while recording. Retry transient errors a bounded number of times. Do not invent rows. **Gated exception:** edit only the orchestration wrapper.
- **Expected & Dependencies:** Successful scans produce identical records.
- **Verify:** Inject one and repeated failures; P0-4 passes.

#### P3-3 · Linux parsing corrupts SSIDs containing colons · High
- **Target:** `RA/network_scanner.py`: `LinuxWiFiScanner._scan_nmcli`.
- **Why:** Output is split on `:` with escaping disabled, shifting signal and frequency fields.
- **Change:** **Gated exception:** parse the fixed trailing fields from the right. Keep the same signal conversion.
- **Expected & Dependencies:** Only currently misparsed rows change. Do not rewrite historical files.
- **Verify:** Parser fixtures with ordinary, empty and colon SSIDs; ordinary results are identical.

#### P3-4 · Upload recovery and clear errors · High
- **Target:** `RA/file_uploader.py`: `upload_single_item`, `_worker_loop`; `RA/local_storage.py`.
- **Why:** Permanent authorization or validation errors retry forever, offset conflicts are not handled specifically, and completed entries accumulate.
- **Change:** Classify errors. Re-init on offset or checksum conflicts; pause permanent errors with a corrective message and manual retry. Archive completed entries. Delete local files only after server-confirmed completion.
- **Expected & Dependencies:** Uploads resume after outages without duplication. Requires P1-1 and P2-3.
- **Verify:** Test disconnect, restart, 401, 403, 422 and already-completed cases.

#### P3-5 · GUI polling and start/stop races · High
- **Target:** `RA/network_scanner.py`: `get_mac_address`; `RA/agent.py`: `get_ui_snapshot`, `start`; `RA/gui.py`: `_poll_ui_updates`, `_on_save_and_start`, `_on_stop`.
- **Why:** A failed MAC match (likely on localized Windows) spawns `netsh` every 200 ms on the UI thread, and the queue file is read at the same rate. Stop during startup can leave a hidden running agent. Partial start is not cleaned up.
- **Change:** Cache success and failure with a refresh interval; serve snapshots from memory. Make startup cancellable and roll it back on failure. **Gated exception** covers `get_mac_address` only.
- **Expected & Dependencies:** A responsive UI whose buttons match the real state.
- **Verify:** Count subprocess calls; repeat start/stop/close quickly.

#### P3-6 · Clock health, secrets and device status · Medium
- **Target:** `RA/device_info.py`: `sync_clock`; `RA/agent.py`; `RA/gui.py`: `_toggle_token_visibility`, `_update_running_telemetry`; `RA/config.py`: `to_file`.
- **Why:** The clock is not resynchronized periodically, the token is visible by default, and the config holds secrets with default file permissions.
- **Change:** Resync only while idle, without changing the offset formula. Warn when the source is `local`. Mask the token by default and restrict file permissions where supported. Show recording, upload queue and recovery state with an actionable message.
- **Expected & Dependencies:** Timestamps never jump within a recording.
- **Verify:** Fake-clock test; manual GUI check on Windows and Linux.

---

### Phase 4: Website UI/UX & Workflows

#### P4-1 · API errors, downloads and reconnect · High
- **Target:** `FE/api/client.js`; `FE/hooks/useWebSocket.js`; `FE/pages/ProcessingPage.jsx`; `FE/components/processing/AuthorizedMedia.jsx`.
- **Why:** Array validation errors render as objects, some download rejections are unhandled, expired tokens reconnect indefinitely, and reconnect does not refresh sessions or runs.
- **Change:** Format errors, share 401 handling, catch downloads, stop reconnecting on auth rejection and refetch the current page after reconnect.
- **Expected & Dependencies:** Actionable, current state. Requires Phase 2.
- **Verify:** Expire a token; restart the backend; trigger a 422 and a failed download.

#### P4-2 · Protect edits and show device work accurately · Medium
- **Target:** `FE/pages/NetworksPage.jsx`, `SessionsPage.jsx`, `SchemaDesignerPage.jsx`; `FE/components/Modal.jsx`.
- **Why:** Scan or refresh events overwrite drafts, device responses can arrive out of order, scan timeout is silent, cached networks go stale, progress forces `Recording`, and backdrop clicks discard forms.
- **Change:** Preserve dirty drafts, ignore stale responses, report timeout, refresh caches, respect terminal states and confirm discard.
- **Expected & Dependencies:** No lost edits.
- **Verify:** Edit while events arrive; switch devices rapidly.

#### P4-3 · Configuration inputs and run readiness · High
- **Target:** `FE/components/processing/ConfigConfigurator.jsx`: `renderField`; `ProcessingPage.jsx`: `handleStartRun`.
- **Why:** Empty partial numeric input becomes 0, list separators disappear while typing, new devices silently get `[0,0]`, agent files use `OK` while defaults expect `detected`, and non-CSV or legacy-schema recordings may not be processable.
- **Change:** Keep text drafts and commit valid numbers. Add a preflight checklist for unpositioned devices, status mismatch, missing CSV and missing columns. Never change values automatically.
- **Expected & Dependencies:** The same valid configuration reaches the backend. Protected functions remain unchanged.
- **Verify:** Type `-105` and a float list; compare request JSON with the baseline; golden tests pass.

#### P4-4 · Shared layout, accessibility and responsiveness · Medium
- **Target:** `FE/styles/theme.css`, `FE/components/`, pages with inline selectable cards and wide tables.
- **Why:** Repeated inline styles make selectable cards, loading states and toolbars diverge.
- **Change:** Extract shared card, loading and toolbar patterns. Check focus handling, keyboard access, RTL/LTR identifiers and layouts at 375, 768 and 1280 px. Keep the current visual identity.
- **Expected & Dependencies:** Consistent behavior with no workflow change.
- **Verify:** `npm run build`, keyboard walkthrough and both themes at all three widths.

---

### Phase 5: Performance & Resource Optimization
Measure before and after each task.

#### P5-1 · Cache discovery · High
- **Target:** New cache module; call site in `discovery.py`: `_collect_csv_sources`.
- **Why:** Every list, preview and run re-reads and hashes all CSV files.
- **Change:** **Gated exception:** cache `inspect_csv_file` results by path, size, mtime, timezone and upload metadata. Return copies, preserving order.
- **Expected & Dependencies:** Identical responses, faster.
- **Verify:** Cold and warm results are equal; a changed file invalidates the entry.

#### P5-2 · Heatmap playback · High
- **Target:** `processing_manager.py`: `get_heatmap_frame`; `FE/components/processing/HeatmapCanvas.jsx`, `PipelineAResults.jsx`, `PipelineBResults.jsx`.
- **Why:** Each frame reloads the NPZ, and default arrays and objects cause redraws on hover.
- **Change:** **Gated exception:** bounded cache of loaded arrays keyed by file and mtime. Use stable defaults and avoid overlapping frame requests. Keep the formulas.
- **Expected & Dependencies:** Smoother playback with bounded memory.
- **Verify:** Exact response comparison; latency and memory profile.

#### P5-3 · Reduce event and request load · Medium
- **Target:** `upload_manager.py`: `write_chunk`; `BE/api/deps.py`: `get_authenticated_device`; `BE/api/audit.py`: `dashboard_summary`; `websocket_manager.py`: `broadcast`; `FE/pages/StoragePage.jsx`.
- **Why:** Every chunk runs PBKDF2, broadcasts and triggers list reloads. The summary loads full tables, and a slow WebSocket delays others.
- **Change:** Short-lived verification cache invalidated on reprovision or removal; throttle progress but always send terminal states; patch rows; use count queries; add send timeouts.
- **Expected & Dependencies:** Lower load with the same final state.
- **Verify:** Count requests for a large upload; test token rotation and a slow client.

#### P5-4 · Bound memory and file intake · Medium
- **Target:** `RA/local_storage.py`: `finalize`; `BE/api/processing.py`: `upload_dataset_files`, `upload_ground_truth`.
- **Why:** JSON rows accumulate and uploaded files are read fully before limits apply.
- **Change:** Stream the journal from P1-4 into byte-compatible JSON. Enforce size and count limits while streaming.
- **Expected & Dependencies:** Stable memory on long recordings.
- **Verify:** Long-run memory test; oversized request returns 413; JSON bytes match P0-4.

---

### Phase 6: Justified Practical Enhancements

#### P6-1 · Receiver health and upload progress · Medium
- **Target:** `RA/agent.py`: `_heartbeat_loop`; `FE/pages/DevicesPage.jsx`, `SessionsPage.jsx`.
- **Why:** Operators cannot see agent queue counts, or upload progress beside the recording.
- **Change:** Add optional queue counts and last upload error to heartbeat metrics. Show them with clock source, disk space and per-recording upload status.
- **Expected & Dependencies:** Older agents show "unavailable".
- **Verify:** Mixed-version agents during a forced outage.

#### P6-2 · Original vs Improved side by side · Medium
- **Target:** `FE/components/processing/PipelineBResults.jsx`: `LocalizationViewer`.
- **Why:** The two maps are viewed on separate stages.
- **Change:** Add a synchronized window selector using the existing heatmap endpoint, with a clearly labelled color scale per map.
- **Expected & Dependencies:** Visualization only. Requires P1-9 and P5-2.
- **Verify:** Each value matches its single-method view.

---

### Phase 7: End-to-End Integration & Final Regression

#### P7-1 · Cross-system fault tests · Critical
- **Target:** `integration_tests/`.
- **Why:** Reliability spans all three components.
- **Change:** Run at least two agents through provision, scan, map, scheduled and immediate start, stop, upload and processing. Inject broker and backend restarts, network loss, agent kill and corrupt chunks.
- **Expected & Dependencies:** No lost or duplicated rows and no stuck states.
- **Verify:** Automated assertions on row counts, checksums and database states.

#### P7-2 · Final drift check and documentation · Critical
- **Target:** All tests; `docs/PROTOCOL_CONTRACT.md`, both READMEs, `README_AR.md`, `.env.example` files.
- **Why:** Behavior and settings will have changed.
- **Change:** Rerun all tests, build the website and agent executable, verify migrations on a database copy, and document new events, settings and recovery steps.
- **Expected & Dependencies:** A releasable system with zero algorithm drift.
- **Verify:** `pytest`, `npm run build`, `receiver_agent/scripts/build_exe.ps1`; golden comparisons show no differences. List every approved gated exception.

## 6. Post-Improvement System Interaction Contract

- **Provisioning:** The website requests a device identity. The backend returns reachable LAN addresses and unique credentials.
- **Control:** The backend saves a command, then publishes it. The agent acknowledges receipt, executes it once and reports the real result. Every state has a failure or timeout path.
- **Capture:** The agent writes locally first. Network loss does not stop capture, and interrupted files are recovered at restart.
- **Reconciliation:** Heartbeats let the backend and agent agree on the active recording after reconnect.
- **Upload:** Upload is resumable and checksum-verified, never overwrites different data, and has status separate from recording status.
- **Processing:** The backend processes unchanged source files with a saved configuration snapshot. The website displays results without recalculating or altering them.
- **Compatibility:** New messages and fields are additive. Upgrade the backend first, then the agents.
