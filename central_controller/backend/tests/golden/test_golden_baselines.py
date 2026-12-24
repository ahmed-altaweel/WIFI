"""Phase 0 (P0-3) Golden Regression Tests for V5, Original, and Improved localization."""

from __future__ import annotations

import copy
import csv
import sys
from pathlib import Path

import numpy as np
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[3]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.processing.shared.data_loader import load_experiment_raw_dataframe  # noqa: E402
from app.processing.shared.persistence import json_safe, load_stage_json  # noqa: E402
from tests.golden.generate_snapshots import ALL_CASES, run_case  # noqa: E402
from tests.golden.helpers import (  # noqa: E402
    BSSID_TX_MAP,
    FIXTURES_DIR,
    SNAPSHOTS_DIR,
    SYNTHETIC_DEVICES,
    assert_csv_exact,
    assert_json_exact,
    assert_npz_exact,
    dataframe_to_snapshot,
    query_heatmap_frames,
    read_json_gz,
    sanitize_json_payload,
)


def _assert_run_matches_snapshot(info: dict, snap_dir: Path, tmp_root: Path) -> None:
    run_dir: Path = info["run_dir"]

    # 1. Summary JSON
    expected_summary = read_json_gz(snap_dir / "summary.json.gz")
    actual_summary = sanitize_json_payload(json_safe(info["summary"]))
    assert_json_exact(actual_summary, expected_summary, f"{snap_dir.name}.summary")

    # 2. All stage JSONs (ignoring only runtime/wall-clock/run_id/absolute paths)
    expected_stages = read_json_gz(snap_dir / "stages.json.gz")
    actual_stage_files = sorted(run_dir.glob("*/result.json"))
    actual_stages = {
        p.parent.name: sanitize_json_payload(load_stage_json(run_dir, p.parent.name))
        for p in actual_stage_files
    }
    assert sorted(actual_stages.keys()) == sorted(expected_stages.keys())
    for sid in expected_stages:
        assert_json_exact(actual_stages[sid], expected_stages[sid], f"{snap_dir.name}.stage[{sid}]")

    # 3. All .npz files (exact value + NaN position equality)
    expected_npzs = sorted((snap_dir / "npz").glob("*.npz"))
    actual_npzs = sorted(run_dir.glob("*.npz"))
    assert [p.name for p in actual_npzs] == [p.name for p in expected_npzs]
    for act_npz, exp_npz in zip(actual_npzs, expected_npzs):
        assert_npz_exact(act_npz, exp_npz)

    # 4. All output .csv files
    expected_csvs = sorted((snap_dir / "csv").glob("*.csv"))
    actual_csvs = sorted(run_dir.glob("*.csv"))
    assert [p.name for p in actual_csvs] == [p.name for p in expected_csvs]
    for act_csv, exp_csv in zip(actual_csvs, expected_csvs):
        assert_csv_exact(act_csv, exp_csv)

    # 5. Heatmap-frame responses
    expected_frames = read_json_gz(snap_dir / "heatmap_frames.json.gz")
    actual_frames = query_heatmap_frames(
        tmp_root=tmp_root,
        run_id=run_dir.name,
        pipeline_id=info["pipeline_id"],
        config_snapshot=info["config"],
        run_output_dir=run_dir,
        queries=info["queries"],
    )
    assert_json_exact(actual_frames, expected_frames, f"{snap_dir.name}.heatmap_frames")


def test_golden_loaded_dataframes_exact():
    expected = read_json_gz(SNAPSHOTS_DIR / "loaded_dataframes.json.gz")

    nb_csv = FIXTURES_DIR / "synthetic_notebook_native.csv"
    raw_nb, rep_nb = load_experiment_raw_dataframe([nb_csv], known_devices=SYNTHETIC_DEVICES)
    assert_json_exact(
        {"df": dataframe_to_snapshot(raw_nb), "report": sanitize_json_payload(rep_nb)},
        expected["notebook_native"],
        "loaded_dataframes.notebook_native",
    )

    agent_csvs = sorted((FIXTURES_DIR / "receiver_agent").glob("synthetic_agent_rx*.csv"))
    raw_ag, rep_ag = load_experiment_raw_dataframe(
        agent_csvs,
        known_devices=SYNTHETIC_DEVICES,
        bssid_tx_map=BSSID_TX_MAP,
        auto_adapt_receiver_schema=True,
        normalize_device_ids=True,
        resolve_bssid_from_session=True,
    )
    assert_json_exact(
        {"df": dataframe_to_snapshot(raw_ag), "report": sanitize_json_payload(rep_ag)},
        expected["receiver_agent_multifile"],
        "loaded_dataframes.receiver_agent_multifile",
    )


@pytest.mark.parametrize("case_name", ALL_CASES)
def test_golden_localization_and_pipeline_outputs(case_name: str, tmp_path: Path):
    info = run_case(case_name, tmp_path / "exec")
    _assert_run_matches_snapshot(info, SNAPSHOTS_DIR / case_name, tmp_path / "pm")

    if case_name == "pipeline_b_all_excess_soft":
        sweep = load_stage_json(info["run_dir"], "parameter_sweep")
        assert sweep is not None
        combos = {(r["Model"], r["Strategy"]) for r in sweep["table"]["rows"]}
        assert ("excess", "local") in combos
        assert ("excess", "nms") in combos
        assert ("excess", "soft") in combos
        assert ("fresnel", "soft") in combos
        assert (info["run_dir"] / "heatmap_Original.npz").is_file()
        assert (info["run_dir"] / "heatmap_Improved.npz").is_file()
    elif case_name.startswith("v5_"):
        assert (info["run_dir"] / "v5_arrays.npz").is_file()
        assert info["summary"]["tracking"]["unique_persons"] >= 1


def test_golden_two_clean_runs_match(tmp_path: Path):
    for case_name in ("v5_notebook", "pipeline_b_all_excess_soft"):
        run1 = run_case(case_name, tmp_path / "run1")
        run2 = run_case(case_name, tmp_path / "run2")
        assert_json_exact(
            sanitize_json_payload(json_safe(run1["summary"])),
            sanitize_json_payload(json_safe(run2["summary"])),
            f"repeat.{case_name}.summary",
        )
        for p1, p2 in zip(sorted(run1["run_dir"].glob("*.npz")), sorted(run2["run_dir"].glob("*.npz"))):
            assert_npz_exact(p1, p2)
        for c1, c2 in zip(sorted(run1["run_dir"].glob("*.csv")), sorted(run2["run_dir"].glob("*.csv"))):
            assert_csv_exact(c1, c2)


def test_golden_perturbation_detected(tmp_path: Path):
    # Verify deliberate one-value perturbations fail NPZ, CSV, stage JSON, and heatmap checks
    v5_info = run_case("v5_notebook", tmp_path / "v5")
    v5_snap = SNAPSHOTS_DIR / "v5_notebook"

    # 1. Perturb one value in v5_arrays.npz
    perturbed_npz = tmp_path / "v5_arrays_perturbed.npz"
    with np.load(v5_info["run_dir"] / "v5_arrays.npz", allow_pickle=False) as d:
        arrays = {k: d[k].copy() for k in d.files}
    arrays["Z"][0, 0] += 1e-7
    np.savez_compressed(perturbed_npz, **arrays)
    with pytest.raises(AssertionError):
        assert_npz_exact(perturbed_npz, v5_snap / "npz" / "v5_arrays.npz")

    # 2. Perturb one cell in tracks_v5.csv
    tracks_path = v5_info["run_dir"] / "tracks_v5.csv"
    with tracks_path.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    assert len(rows) > 1
    rows[1][2] = str(float(rows[1][2]) + 0.001)
    perturbed_csv = tmp_path / "tracks_v5.csv"
    with perturbed_csv.open("w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows(rows)
    with pytest.raises(AssertionError):
        assert_csv_exact(perturbed_csv, v5_snap / "csv" / "tracks_v5.csv")

    # 3. Perturb one field in stage JSON
    exp_stages = read_json_gz(v5_snap / "stages.json.gz")
    act_stage = copy.deepcopy(exp_stages["v5_z_scoring"])
    act_stage["thresholds"][0] += 1e-6
    with pytest.raises(AssertionError):
        assert_json_exact(act_stage, exp_stages["v5_z_scoring"], "perturbed_stage")

    # 4. Perturb one heatmap-frame pixel
    exp_frames = read_json_gz(v5_snap / "heatmap_frames.json.gz")
    act_frames = copy.deepcopy(exp_frames)
    act_frames[0]["response"]["values"][0][0] += 1e-6
    with pytest.raises(AssertionError):
        assert_json_exact(act_frames, exp_frames, "perturbed_heatmap")

    # 5. Perturb one value in heatmap_Improved.npz
    imp_info = run_case("improved_excess_local", tmp_path / "imp")
    imp_snap = SNAPSHOTS_DIR / "improved_excess_local"
    perturbed_imp_npz = tmp_path / "heatmap_Improved_perturbed.npz"
    with np.load(imp_info["run_dir"] / "heatmap_Improved.npz", allow_pickle=False) as d:
        imp_arrays = {k: d[k].copy() for k in d.files}
    imp_arrays["ev"][0, 0] += 1e-7
    np.savez_compressed(perturbed_imp_npz, **imp_arrays)
    with pytest.raises(AssertionError):
        assert_npz_exact(perturbed_imp_npz, imp_snap / "npz" / "heatmap_Improved.npz")
