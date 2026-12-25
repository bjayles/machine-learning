"""Stage `log`: the run recorded in MLflow, and its receipt (project ADR-0012)."""

import json
import os
import subprocess
from pathlib import Path

import pandas as pd
import yaml

from hdb_resale.stages.common import (
    MODEL,
    PRICE_RANGE,
    RAW,
    RECEIPT,
    SNAPSHOT,
    SUMMARY,
    WINDOWS,
    load_params,
)


def run(params_path: Path) -> None:
    """Log the run to MLflow, then write the receipt dvc.yaml declares as output."""
    # The MLflow App, named by MLflow's standard setting. No fallback to a local file:
    # runs logged there would be missing from the shared history (ADR-0012)
    tracking_uri = os.environ.get("MLFLOW_TRACKING_URI")
    if not tracking_uri:
        raise SystemExit(
            "`hdb-resale log` needs MLFLOW_TRACKING_URI, the MLflow App's ARN:"
            " export MLFLOW_TRACKING_URI=$(terraform -chdir=infra output -raw"
            " mlflow_tracking_uri)"
        )
    # Imported here: only this stage needs MLflow, an optional dependency
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    try:
        from hdb_resale.tracking import (
            ARTIFACT_LOCATION,
            log_run,
            snapshot_tags,
            uncommitted_patch,
        )
    except ModuleNotFoundError as missing:
        raise SystemExit(
            f"`hdb-resale log` needs the tracking extra ({missing.name} is missing):"
            " install hdb-resale[tracking]"
        ) from missing

    # Changes DVC makes during the run (dvc.lock, outputs) aren't local edits
    patch = uncommitted_patch(Path("."), exclude=["dvc.lock", "metrics", "models"])
    snapshot = snapshot_tags(
        yaml.safe_load(Path("dvc.lock").read_text()),
        yaml.safe_load(SNAPSHOT.read_text()),
        str(RAW),
    )
    if snapshot["data.snapshot_recorded"] == "False":
        print(f"Warning: {RAW} isn't recorded by DVC: run `dvc add {RAW}` and push")
    run_id = log_run(
        params=load_params(params_path),
        summary=json.loads(SUMMARY.read_text()),
        windows=pd.read_csv(WINDOWS),
        price_range=json.loads(PRICE_RANGE.read_text()),
        artifacts=[MODEL, SUMMARY, WINDOWS, PRICE_RANGE],
        tags=_context(patch, snapshot),
        patch=patch,
        tracking_uri=tracking_uri,
        # Ours, for where a new experiment's files go: tests and CI log elsewhere
        artifact_location=os.environ.get(
            "HDB_RESALE_ARTIFACT_LOCATION", ARTIFACT_LOCATION
        ),
    )
    RECEIPT.write_text(json.dumps({"mlflow_run_id": run_id}, indent=2) + "\n")
    print(f"Logged MLflow run {run_id}; receipt in {RECEIPT}")


def _context(patch: str, snapshot: dict[str, str]) -> dict[str, str]:
    """Where the run came from: the git commit, local changes, the snapshot's hash."""
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    return {
        "git.commit": commit,
        # When True, the run's uncommitted.patch holds the changes
        "git.uncommitted_changes": str(bool(patch)),
        **snapshot,
    }
