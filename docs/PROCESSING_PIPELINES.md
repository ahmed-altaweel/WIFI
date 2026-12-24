# WiFi Data Processing, Localization & Tracking Pipelines

This document describes the server-side scientific processing system integrated into the **Vision Through WiFi** Central Controller.

## 1. Architecture Overview

The processing engine runs inside the Central Controller backend (`central_controller/backend/app/processing/`) and is controlled from the **المعالجة والتوطين** (`ProcessingPage`) view in the React frontend.

### Shared Infrastructure (`app/processing/shared/`)
Genuinely shared non-algorithmic tasks are implemented once without sharing mutable pipeline state:
- **File Discovery & Experiment Grouping (`discovery.py`)**: Scans uploaded files and `storage_root` (`data/recordings/`) plus optional `data/datasets/` without modifying any original CSV files. Groups files by `Session_ID` and analyzes actual measurement timestamps, contiguous recording segments, status counts, and BSSID→TX mappings.
- **CSV Reading & Normalization (`data_loader.py`)**: Supports both **Notebook-native CSVs** (`Scan_Start, Scan_End, Scan_ID, Session_ID, Receiver, Transmitter, RSSI_dBm, Status`) and **Receiver Agent CSVs** (`Timestamp, Session_ID, Recording_ID, Receiver_ID, Transmitter_ID, SSID, BSSID, RSSI_dBm, ..., Status`), preserving all original columns and recording every adaptation in the stage loading report.
- **Parameter Schemas & Validation (`schemas.py`)**: Defines all configurable parameters, defaults, units, constraints, and read-only auto-calculated descriptors for both pipelines independently.
- **Persistence & Exports (`persistence.py`, `services/processing_manager.py`)**: Persists immutable configuration snapshots (`processing_configs`, `processing_runs`, `processing_stage_results` in SQLite), per-stage JSON payloads, `.npz` array caches for interactive frame/window heatmaps, high-resolution matplotlib figures, and downloadable ZIP/JSON/Markdown bundles.

## 2. Independent Processing Pipelines

### Pipeline A: WiFi Localization V5 (`pipeline_a_v5`)
Source: `wifi_localization_v5 (1).ipynb`
- **Stages**:
  1. `v5_load_prepare`: Timestamp parsing (`seconds`), status/RSSI masking, duplicate `(t, rx, tx)` removal, device filtering, and `REFERENCE` / `ANALYZE` validation.
  2. `v5_detector_calibration`: `Detector` initialization — dynamic window `W`, 60%/40% reference baseline/calibration split, `bin_links()`, per-link median/std/count/threshold, link-length-derived `sig`, `sep`, `cell`, `gate`, `Wm`, `kappa`, and blind-area fraction.
  3. `v5_z_scoring`: Windowed `z = max(|m - mu|/sd, packet_loss)` and evidence `clip(z - thr, 0, 6)`.
  4. `v5_joint_tracking`: Joint multi-source log-likelihood localization (`joint_gain`, `joint`) and `Tracks` Hungarian association with `confirm` and `HOLD_S` retention.
  5. `v5_results_export`: `tracks_v5.csv`, optional `tracking_v5.gif`, and optional `TRUTH_CSV` evaluation (`within_1m_recall`, `within_1m_precision`, `median_error_m`).

### Pipeline B: Comprehensive RSSI Analysis, Localization & Tracking (`pipeline_b_comprehensive`)
Source: `wifi_localization_analysis_and_tracking_(2).ipynb`
- **Execution Modes**: `custom`, `raw`, `original`, `improved`, `compare`, `tracks`, `all` plus granular `RUN_CONFIG` stage toggles and strict stage dependency enforcement.
- **Ordered Stages**:
  1. `load_data` (Validation & column/type audit)
  2. `raw_analysis` (Basic/link stats, distributions, repetition, IQR/Z/MAD/RecordingCheck outliers, receiver MAD flags)
  3. `signal_analysis` (Per-link RSSI time series, rolling mean/SD, jump peaks)
  4. `link_quality_analysis` (`Base` & `Quality` scores and link rankings)
  5. `preprocessing` (Exact sequential filtering audit & period counts)
  6. `window_analysis` (EMA `ALPHA=0.6` window means, sample SDs, reading counts, gap detection, waterfalls)
  7. `reference_analysis` (`REF` baseline & noise matrices with `SIGMA_FLOOR` and `USE` median fallback)
  8. `detection_analysis` (`link_z`, `hit_mask`, `evidence`, `EMPTY` vs `PERSON` comparison)
  9. `diagnostics` (Shift & Jitter scores, correlation matrix, geometric coverage, reciprocal path correlation)
  10. `pca` & 11. `nmf` (Exploratory temporal components)
  12. `original_localization` (`Original` method: excess-path weights, `EMPTY` 99th-percentile calibration, `refine`, `SUPPRESS_GAIN`)
  13. `improved_localization` (`Improved` method: causal `reliability()`, `excess`/`fresnel` weights, `local`/`nms`/`soft` peak extraction, prominence, geometric `crossings()` & `independent()` checks, rejection audit)
  14. `localization_comparison` (Simultaneous peak separation, support Jaccard, optional `GROUND_TRUTH_PATH` evaluation)
  15. `parameter_sweep` (Sensitivity sweep over `sigma_values`, strategies, and optional Fresnel)
  16. `spatial_analysis` (`original` & `complete` hierarchical clustering, `Median_m`/`P90_m` dispersion, `support_audit`)
  17. `export_windows` (Per-window interactive map indexing)
  18. `offline_tracking` (Hungarian assignment, `MAX_STEP`, `MAX_GAP`, `MIN_TRACK_LEN`, centered `SMOOTH_WINDOW`, velocity/direction/confidence)
  19. `live_tracking` (Causal `KalmanTrack` + `OnlineTracker` step-by-step replay)
  20. `sonar_visualization` (Geometric polar azimuth & radial distance from `SONAR_ORIGIN`)
  21. `final_report` (Dataset summary, assessment table, limitations, CSV/JSON/report exports)

## 3. Known Limitations & Scientific Integrity Notes
- Neither pipeline generates synthetic RSSI data or fabricates ground-truth metrics when no ground-truth CSV is supplied.
- Missing measurements (`NaN` / non-`OK` status) are preserved as missing and are never interpreted as `0 dBm`.
- Areas not crossed by any TX-RX link cannot be measured or localized.
- In Sonar visualization, the radius (`Range_m`) is the geometric Euclidean distance from `SONAR_ORIGIN`, **not** a measured wireless propagation / Time-of-Flight distance.
- Without an independent Ground Truth reference file, confirmed tracks and spatial clusters indicate repeated signal disturbances rather than verified human identities.

## 4. Verified Algorithm Inventory & Existing Test Baseline (P0-1)

A full repository, git history (`3ed183d` through `9a6f5c5`), and historical notebook search (`wifi_localization_analysis_and_tracking_(2).ipynb` [62 cells] and `wifi_localization_v5 (1).ipynb` [9 cells] from commit `ad881eb`) was performed using search terms `multi-resolution`, `multi_resolution`, `multiresolution`, `regularized`, `least_squares`, `least squares`, `lstsq`, `ridge`, `tikhonov`, `tomograph`, `RTI`, and `wifi_rssi_logger`.

- **Confirmed Present (Protected):**
  1. **Original Localization** — `find_sources_original`, `heat_from`, `refine`, `vectors` in `central_controller/backend/app/processing/pipeline_b/math_core.py` and `st_original_loc` in `central_controller/backend/app/processing/pipeline_b/engine.py`.
  2. **Improved Multi-Source Localization** — `proposed_heat`, `local_peaks`, `extract_improved`, `independent_links` in `central_controller/backend/app/processing/pipeline_b/math_core.py` and `_run_improved_variant` / `st_improved_loc` / `st_parameter_sweep` in `central_controller/backend/app/processing/pipeline_b/engine.py` (weight models: `excess`, `fresnel`; strategies: `local`, `nms`, `soft`).
  3. **V5 Joint Localization** — `bin_links`, `Detector`, `joint_gain`, `joint`, `run_v5`, `compute_v5_heatmap`, `Tracks` in `central_controller/backend/app/processing/pipeline_a/engine.py`.
- **Confirmed Absent:**
  - *Multi-Resolution Grid Localization*: not found in source, git history, or notebooks.
  - *Regularized Least Squares / Ridge / Tikhonov*: not found in source, git history, or notebooks.
  - *Radio Tomographic Imaging (RTI)*: not found in source, git history, or notebooks.
  - `wifi_rssi_logger.py`: not found in working tree or git history.
- **Existing Automated Test Inventory (24 tests, all passing prior to Phase 0 edits):**
  - `receiver_agent/tests/test_receiver_agent.py` (11 unit tests)
  - `integration_tests/test_end_to_end.py` (2 integration tests)
  - `integration_tests/test_processing_pipelines.py` (5 pipeline & API tests)
  - `integration_tests/test_schema_distribution_and_timeouts.py` (2 MQTT/WebSocket timeout tests)
  - `integration_tests/test_schemas_and_security.py` (4 schema & security tests)
