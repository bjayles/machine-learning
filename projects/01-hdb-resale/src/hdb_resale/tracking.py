"""Log one pipeline run to MLflow: its settings, scores, files and context.

The `log` stage calls `log_run()` last, once `evaluate`, `price-range` and `train` are done (see
dvc.yaml). Where runs go is decided in project ADR-0012: the project's MLflow App on
AWS for the run records, named by the standard MLFLOW_TRACKING_URI setting. The App
stores the files in the S3 prefix Terraform gives it (infra/mlflow.tf).
"""

import os
import subprocess
import tempfile
from pathlib import Path

import mlflow
import pandas as pd
from mlflow.tracking import MlflowClient

EXPERIMENT = "hdb-resale"


def log_run(
    *,
    params: dict,
    summary: dict,
    windows: pd.DataFrame,
    price_range: dict,
    artifacts: list[Path],
    tags: dict[str, str],
    tracking_uri: str,
    patch: str = "",
    artifact_location: str | None = None,
) -> str:
    """Log one run to the project's experiment and return its run ID.

    Args:
        params: The settings, as in params.yaml (one dict per section).
        summary: Average scores per estimator and period, plus the good-enough
            checks, as written by `evaluate()` to metrics/summary.json.
        windows: Scores per backtest window, as in metrics/windows.csv: one row per
            estimator, period and window, in month order.
        price_range: The range shipped and its test coverage, as in
            metrics/price_range.json.
        artifacts: Files to attach to the run (the model, the metrics files).
        tags: Context, such as the git commit and the snapshot's hash.
        tracking_uri: Where the run records go: the MLflow App's ARN (or a local
            SQLite file, in tests).
        patch: The uncommitted changes, from `uncommitted_patch()`; attached as
            uncommitted.patch when not empty, so the run can be rebuilt exactly.
        artifact_location: Where the experiment's files go, when it is first
            created. None on the MLflow App, which refuses one: it stores them where
            Terraform says. Tests give a temporary folder.
    """
    client = MlflowClient(tracking_uri)
    # The experiment is created once; its file location is fixed from then on
    experiment = client.get_experiment_by_name(EXPERIMENT)
    experiment_id = (
        experiment.experiment_id
        if experiment
        else client.create_experiment(EXPERIMENT, artifact_location=artifact_location)
    )

    mlflow.set_tracking_uri(tracking_uri)
    with mlflow.start_run(experiment_id=experiment_id) as run:
        mlflow.set_tags(tags)
        # Settings, named by params.yaml section, such as model.train_months
        mlflow.log_params(
            {
                f"{section}.{name}": value
                for section, values in params.items()
                for name, value in values.items()
            }
        )
        mlflow.log_metrics(_summary_metrics(summary))
        mlflow.log_metrics(
            {
                f"price_range.{name}": price_range[name]
                for name in ("low", "high", "test_coverage")
            }
            | {
                f"price_range.street_or_town.{name}": value
                for name, value in price_range.get("street_or_town", {}).items()
            }
        )
        _log_windows(windows)
        for path in artifacts:
            mlflow.log_artifact(str(path))
        if patch:
            mlflow.log_text(patch, "uncommitted.patch")
    return run.info.run_id


def uncommitted_patch(folder: Path, exclude: list[str]) -> str:
    """Return the folder's changes since the last commit, as a patch ("" if none).

    Includes files never added to git (but not ignored ones), which `git diff` alone
    would miss. `git checkout <commit>` then `git apply` the patch rebuilds the
    working folder the run used.

    Args:
        folder: The folder whose changes count (the project), inside a git repo.
        exclude: Paths in `folder` to leave out, such as the pipeline's outputs.
    """

    def git(*command: str, env: dict | None = None) -> str:
        return subprocess.run(
            ["git", *command],
            cwd=folder,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    pathspec = [".", *(f":!{path}" for path in exclude)]
    # A throwaway index (git's staging area), so the real one stays untouched
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
        git("read-tree", "HEAD", env=env)
        git("add", "--all", "--", *pathspec, env=env)
        return git("diff", "--cached", "--binary", "HEAD", "--", *pathspec, env=env)


def _summary_metrics(summary: dict) -> dict[str, float]:
    """Flatten the summary: "model.test.log_mae", and "good_enough.all" as 1 or 0."""
    checks = summary["good_enough"]
    metrics = {f"good_enough.{name}": float(passed) for name, passed in checks.items()}
    for estimator, periods in summary.items():
        if estimator == "good_enough":
            continue
        for period, scores in periods.items():
            for metric, value in scores.items():
                metrics[f"{estimator}.{period}.{metric}"] = value
    return metrics


def _log_windows(windows: pd.DataFrame) -> None:
    """Log each period's scores per backtest window as steps 1, 2, ... (a curve)."""
    scores = windows.columns.drop(["estimator", "period", "month"])
    for (estimator, period), rows in windows.groupby(["estimator", "period"]):
        for step, row in enumerate(rows.sort_values("month").itertuples(), start=1):
            mlflow.log_metrics(
                {
                    f"window.{estimator}.{period}.{metric}": float(getattr(row, metric))
                    for metric in scores
                },
                step=step,
            )


def snapshot_tags(lock: dict, recorded: dict, raw: str) -> dict[str, str]:
    """Tag the raw snapshot the pipeline used, and whether DVC has it recorded.

    The hash comes from dvc.lock, which `dvc repro` updates after each stage, so it
    is the file `clean` actually read. When it differs from the hash in the
    snapshot's .dvc file, the snapshot was downloaded but never `dvc add`-ed: it is
    on no remote, and the run can't be rebuilt elsewhere.

    Args:
        lock: dvc.lock, parsed.
        recorded: The snapshot's .dvc file (as written by `dvc add`), parsed.
        raw: The snapshot's path, as dvc.lock lists it.
    """
    used = next(
        dep["md5"] for dep in lock["stages"]["clean"]["deps"] if dep["path"] == raw
    )
    return {
        "data.snapshot_md5": used,
        "data.snapshot_recorded": str(used == recorded["outs"][0]["md5"]),
    }
