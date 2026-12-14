"""Command-line entry point: the `hdb-resale` command you type in the terminal.

`pyproject.toml` ([project.scripts]) maps the `hdb-resale` command to `main()` below,
so `uv run hdb-resale <subcommand>` ends up here. This file only reads what was typed
(which subcommand, which options) and calls the matching function elsewhere in the
package; it contains no project logic itself.

Subcommands (all but `ingest` are pipeline stages, run by `dvc repro`, see dvc.yaml):
    ingest             Download a full snapshot of the resale dataset (see ingest.py).
    clean              Clean the raw snapshot into data/interim (see clean.py).
    backtest-baseline  Backtest the reference baseline on both periods (see backtest.py).
    backtest-model     Backtest the model on both periods (see backtest.py).
    evaluate           Score both backtests and check the good-enough threshold (see evaluate.py).
    train              Fit the model to ship on the latest complete months (see train.py).
    log                Log the run to MLflow and write its receipt (see tracking.py).

Settings (the model's, the baseline's, the backtest's) come from params.yaml.

Run `uv run hdb-resale --help` (or `... ingest --help`) to list them and their options.
"""

import argparse
import json
import os
import pickle
import subprocess
from pathlib import Path

import pandas as pd
import yaml

from hdb_resale.backtest import backtest_periods
from hdb_resale.baselines import TownFlatTypeMedian
from hdb_resale.clean import clean
from hdb_resale.evaluate import evaluate
from hdb_resale.ingest import ingest
from hdb_resale.models import HedonicRegression
from hdb_resale.train import train

CLEANED = Path("data/interim/resale.parquet")
MODEL_PREDICTIONS = Path("data/predictions/model.parquet")
BASELINE_PREDICTIONS = Path("data/predictions/baseline.parquet")
RAW = "data/raw/resale.csv"
SNAPSHOT = Path("data/raw/resale.csv.dvc")
RECEIPT = Path("metrics/mlflow_run.json")


def main() -> None:
    """Parse the subcommand and its options, then run the matching function."""
    parser = argparse.ArgumentParser(
        prog="hdb-resale", description="HDB resale price estimator."
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    # hdb-resale ingest
    ingest_parser = subcommands.add_parser(
        "ingest", help="Download a full snapshot of the resale dataset."
    )
    ingest_parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("data/raw"),
        help="Where to write the snapshot (default: data/raw, relative to where you run the command).",
    )

    # hdb-resale clean
    clean_parser = subcommands.add_parser(
        "clean", help="Clean the raw snapshot into a typed table."
    )
    clean_parser.add_argument(
        "--raw",
        type=Path,
        default=Path("data/raw/resale.csv"),
        help="Raw snapshot to read (default: data/raw/resale.csv).",
    )
    clean_parser.add_argument(
        "--out",
        type=Path,
        default=Path("data/interim/resale.parquet"),
        help="Where to write the cleaned table (default: data/interim/resale.parquet).",
    )

    # The pipeline stages: fixed paths (dvc.yaml lists them), settings from params.yaml
    for name, help_text in [
        ("backtest-baseline", "Backtest the reference baseline on both periods."),
        ("backtest-model", "Backtest the model on both periods."),
        ("evaluate", "Score both backtests and check the good-enough threshold."),
        ("train", "Fit the model to ship on the latest complete months."),
        ("log", "Log the run to MLflow and write its receipt."),
    ]:
        stage_parser = subcommands.add_parser(name, help=help_text)
        stage_parser.add_argument(
            "--params",
            type=Path,
            default=Path("params.yaml"),
            help="Settings file (default: params.yaml).",
        )

    args = parser.parse_args()

    if args.command == "ingest":
        metadata = ingest(args.out_dir)
        print(f"Saved {metadata['rows']:,} rows to {args.out_dir / metadata['file']}")

    if args.command == "clean":
        # Parquet keeps the types clean() sets (monthly periods, text blocks)
        cleaned = clean(pd.read_csv(args.raw, dtype={"block": str}))
        args.out.parent.mkdir(parents=True, exist_ok=True)
        cleaned.to_parquet(args.out, index=False)
        print(f"Saved {len(cleaned):,} cleaned rows to {args.out}")

    if args.command in {"backtest-baseline", "backtest-model", "train"}:
        params = yaml.safe_load(args.params.read_text())
        cleaned = pd.read_parquet(CLEANED)
        model_params = dict(params["model"])
        train_months = model_params.pop("train_months")

    if args.command == "backtest-baseline":
        baseline = TownFlatTypeMedian(**params["baseline"])
        predictions = backtest_periods(cleaned, baseline, **params["backtest"])
        _save_parquet(predictions, BASELINE_PREDICTIONS)

    if args.command == "backtest-model":
        predictions = backtest_periods(
            cleaned,
            HedonicRegression(**model_params),
            train_months=train_months,
            **params["backtest"],
        )
        _save_parquet(predictions, MODEL_PREDICTIONS)

    if args.command == "evaluate":
        windows, summary = evaluate(
            pd.read_parquet(MODEL_PREDICTIONS), pd.read_parquet(BASELINE_PREDICTIONS)
        )
        Path("metrics").mkdir(exist_ok=True)
        windows.to_csv("metrics/windows.csv", index=False)
        Path("metrics/summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary["model"], indent=2))
        print(f"Good enough on the test period: {summary['good_enough']['all']}")

    if args.command == "train":
        model = train(cleaned, HedonicRegression(**model_params), train_months)
        Path("models").mkdir(exist_ok=True)
        with open("models/model.pkl", "wb") as f:
            pickle.dump(model, f)
        print(
            f"Saved the model, trained up to {model.latest_month_}, to models/model.pkl"
        )

    if args.command == "log":
        _log(yaml.safe_load(args.params.read_text()))


def _log(params: dict) -> None:
    """Log the run to MLflow, then write the receipt dvc.yaml declares as output."""
    # Imported here: only this stage needs MLflow, an optional dependency
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    try:
        from hdb_resale.tracking import (
            ARTIFACT_LOCATION,
            TRACKING_URI,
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
        RAW,
    )
    if snapshot["data.snapshot_recorded"] == "False":
        print(f"Warning: {RAW} isn't recorded by DVC: run `dvc add {RAW}` and push")
    run_id = log_run(
        params=params,
        summary=json.loads(Path("metrics/summary.json").read_text()),
        windows=pd.read_csv("metrics/windows.csv"),
        artifacts=[
            Path("models/model.pkl"),
            Path("metrics/summary.json"),
            Path("metrics/windows.csv"),
        ],
        tags=_context(patch, snapshot),
        patch=patch,
        # MLflow's standard setting wins, so a server needs no code change (ADR-0007)
        tracking_uri=os.environ.get("MLFLOW_TRACKING_URI", TRACKING_URI),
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


def _save_parquet(predictions: pd.DataFrame, path: Path) -> None:
    """Write a backtest's estimates, creating the folder if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    predictions.to_parquet(path, index=False)
    print(f"Saved {len(predictions):,} estimates to {path}")
