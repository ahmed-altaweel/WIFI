"""Generate deterministic synthetic fixtures and golden snapshots for Phase 0 (P0-3)."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

from app.processing.pipeline_a.engine import PipelineAExecutor
from app.processing.pipeline_b.engine import PipelineBExecutor
from app.processing.shared.data_loader import load_experiment_raw_dataframe
from app.processing.shared.persistence import json_safe, load_stage_json
from app.processing.shared.schemas import PIPELINE_A_ID, PIPELINE_B_ID

from tests.golden.helpers import (  # noqa: E402
    BSSID_TX_MAP,
    FIXTURES_DIR,
    SNAPSHOTS_DIR,
    SYNTHETIC_DEVICES,
    build_pipeline_a_config,
    build_pipeline_b_config,
    dataframe_to_snapshot,
    generate_synthetic_notebook_native_csv,
    generate_synthetic_receiver_agent_csvs,
    query_heatmap_frames,
    sanitize_json_payload,
    write_json_gz,
)


def _snapshot_run_outputs(
    *,
    run_dir: Path,
    snap_dir: Path,
    pipeline_id: str,
    config: Dict[str, Any],
    summary: Dict[str, Any],
    heatmap_queries: List[Tuple[str, int]],
    tmp_root: Path,
) -> None:
    snap_dir.mkdir(parents=True, exist_ok=True)
    write_json_gz(snap_dir / "summary.json.gz", sanitize_json_payload(json_safe(summary)))

    # 1. Stage result JSONs (do NOT store PNGs)
    stages_bundle: Dict[str, Any] = {}
    for stage_json_path in sorted(run_dir.glob("*/result.json")):
        stage_id = stage_json_path.parent.name
        payload = load_stage_json(run_dir, stage_id)
        stages_bundle[stage_id] = sanitize_json_payload(payload)
    write_json_gz(snap_dir / "stages.json.gz", stages_bundle)

    # 2. NPZ archives
    npz_dir = snap_dir / "npz"
    npz_dir.mkdir(parents=True, exist_ok=True)
    for npz_path in sorted(run_dir.glob("*.npz")):
        shutil.copy2(npz_path, npz_dir / npz_path.name)

    # 3. Output CSVs
    csv_dir = snap_dir / "csv"
    csv_dir.mkdir(parents=True, exist_ok=True)
    for csv_path in sorted(run_dir.glob("*.csv")):
        shutil.copy2(csv_path, csv_dir / csv_path.name)

    # 4. Heatmap-frame responses via ProcessingManager.get_heatmap_frame
    frames = query_heatmap_frames(
        tmp_root=tmp_root,
        run_id=run_dir.name,
        pipeline_id=pipeline_id,
        config_snapshot=config,
        run_output_dir=run_dir,
        queries=heatmap_queries,
    )
    write_json_gz(snap_dir / "heatmap_frames.json.gz", frames)


def run_case(case_name: str, out_base: Path) -> Dict[str, Any]:
    """Execute one golden scenario into out_base/<case_name> and return metadata."""
    nb_csv = FIXTURES_DIR / "synthetic_notebook_native.csv"
    agent_csvs = sorted((FIXTURES_DIR / "receiver_agent").glob("synthetic_agent_rx*.csv"))
    run_dir = out_base / f"run_{case_name}"

    if case_name == "v5_notebook":
        cfg = build_pipeline_a_config(status_ok="detected")
        summary = PipelineAExecutor(
            run_id=f"golden-{case_name}",
            file_paths=[nb_csv],
            config=cfg,
            output_dir=run_dir,
        ).execute()
        return {"pipeline_id": PIPELINE_A_ID, "config": cfg, "summary": summary, "run_dir": run_dir, "queries": [("v5", 0), ("v5", 100), ("v5", 250)]}

    if case_name == "v5_agent_multifile":
        cfg = build_pipeline_a_config(status_ok="OK")
        summary = PipelineAExecutor(
            run_id=f"golden-{case_name}",
            file_paths=agent_csvs,
            config=cfg,
            output_dir=run_dir,
            bssid_tx_map=BSSID_TX_MAP,
        ).execute()
        return {"pipeline_id": PIPELINE_A_ID, "config": cfg, "summary": summary, "run_dir": run_dir, "queries": [("v5", 0), ("v5", 100), ("v5", 250)]}

    if case_name == "pipeline_b_all_excess_soft":
        cfg = build_pipeline_b_config(
            mode="all",
            status_ok="detected",
            improved_model="excess",
            improved_strategy="soft",
            frequency_ghz=2.4,
        )
        summary = PipelineBExecutor(
            run_id=f"golden-{case_name}",
            file_paths=[nb_csv],
            config=cfg,
            output_dir=run_dir,
        ).execute()
        return {
            "pipeline_id": PIPELINE_B_ID,
            "config": cfg,
            "summary": summary,
            "run_dir": run_dir,
            "queries": [("original", 0), ("original", 30), ("original", 65), ("improved", 0), ("improved", 30), ("improved", 65)],
        }

    if case_name == "pipeline_b_agent_multifile":
        cfg = build_pipeline_b_config(
            mode="custom",
            status_ok="OK",
            improved_model="excess",
            improved_strategy="soft",
            frequency_ghz=None,
            run_config_override={
                "raw_analysis": False,
                "signal_analysis": False,
                "link_quality_analysis": False,
                "diagnostics": False,
                "pca": False,
                "nmf": False,
                "parameter_sweep": False,
                "spatial_analysis": False,
                "offline_tracking": False,
                "live_tracking": False,
                "sonar_visualization": False,
            },
        )
        summary = PipelineBExecutor(
            run_id=f"golden-{case_name}",
            file_paths=agent_csvs,
            config=cfg,
            output_dir=run_dir,
            bssid_tx_map=BSSID_TX_MAP,
        ).execute()
        return {
            "pipeline_id": PIPELINE_B_ID,
            "config": cfg,
            "summary": summary,
            "run_dir": run_dir,
            "queries": [("original", 0), ("original", 30), ("improved", 0), ("improved", 30)],
        }

    variant_map = {
        "improved_excess_local": ("excess", "local", None),
        "improved_excess_nms": ("excess", "nms", None),
        "improved_fresnel_soft": ("fresnel", "soft", 2.4),
    }
    if case_name in variant_map:
        model, strategy, freq = variant_map[case_name]
        cfg = build_pipeline_b_config(
            mode="improved",
            status_ok="detected",
            improved_model=model,
            improved_strategy=strategy,
            frequency_ghz=freq,
        )
        summary = PipelineBExecutor(
            run_id=f"golden-{case_name}",
            file_paths=[nb_csv],
            config=cfg,
            output_dir=run_dir,
        ).execute()
        return {
            "pipeline_id": PIPELINE_B_ID,
            "config": cfg,
            "summary": summary,
            "run_dir": run_dir,
            "queries": [("improved", 0), ("improved", 30), ("improved", 65)],
        }

    raise ValueError(f"Unknown golden case: {case_name}")


ALL_CASES = [
    "v5_notebook",
    "v5_agent_multifile",
    "pipeline_b_all_excess_soft",
    "pipeline_b_agent_multifile",
    "improved_excess_local",
    "improved_excess_nms",
    "improved_fresnel_soft",
]


def main() -> None:
    if FIXTURES_DIR.exists():
        shutil.rmtree(FIXTURES_DIR)
    if SNAPSHOTS_DIR.exists():
        shutil.rmtree(SNAPSHOTS_DIR)

    nb_csv = generate_synthetic_notebook_native_csv(FIXTURES_DIR / "synthetic_notebook_native.csv")
    agent_csvs = generate_synthetic_receiver_agent_csvs(FIXTURES_DIR / "receiver_agent")

    # Snapshot loaded dataframes for both formats
    raw_nb, rep_nb = load_experiment_raw_dataframe(
        [nb_csv],
        known_devices=SYNTHETIC_DEVICES,
    )
    raw_ag, rep_ag = load_experiment_raw_dataframe(
        agent_csvs,
        known_devices=SYNTHETIC_DEVICES,
        bssid_tx_map=BSSID_TX_MAP,
        auto_adapt_receiver_schema=True,
        normalize_device_ids=True,
        resolve_bssid_from_session=True,
    )
    write_json_gz(
        SNAPSHOTS_DIR / "loaded_dataframes.json.gz",
        {
            "notebook_native": {
                "df": dataframe_to_snapshot(raw_nb),
                "report": sanitize_json_payload(rep_nb),
            },
            "receiver_agent_multifile": {
                "df": dataframe_to_snapshot(raw_ag),
                "report": sanitize_json_payload(rep_ag),
            },
        },
    )

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        for idx, case_name in enumerate(ALL_CASES):
            info = run_case(case_name, tmp_path)
            _snapshot_run_outputs(
                run_dir=info["run_dir"],
                snap_dir=SNAPSHOTS_DIR / case_name,
                pipeline_id=info["pipeline_id"],
                config=info["config"],
                summary=info["summary"],
                heatmap_queries=info["queries"],
                tmp_root=tmp_path / f"pm_{idx}",
            )
            print(f"Generated snapshot for {case_name}")


if __name__ == "__main__":
    main()
