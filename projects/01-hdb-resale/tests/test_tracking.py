"""Tests for logging a pipeline run to MLflow (project ADR-0007)."""

import subprocess

import pandas as pd
import pytest
from mlflow.tracking import MlflowClient

from hdb_resale.evaluate import evaluate
from hdb_resale.tracking import log_run, snapshot_tags, uncommitted_patch


def periods_predictions(over: float) -> pd.DataFrame:
    """Two windows per period, every estimate `over` (0.1 = 10%) above the price."""
    return pd.DataFrame(
        {
            "period": ["validation", "validation", "test", "test"],
            "month": [
                pd.Period(m, freq="M")
                for m in ["2024-01", "2024-02", "2024-03", "2024-04"]
            ],
            "resale_price": [500_000.0] * 4,
            "estimate": [500_000.0 * (1 + over)] * 4,
        }
    )


@pytest.fixture
def logged(tmp_path):
    """Log one run to a throwaway local store, and return a client and the run."""
    windows, summary = evaluate(periods_predictions(0.02), periods_predictions(0.1))
    model = tmp_path / "model.pkl"
    model.write_bytes(b"a model")
    tracking_uri = f"sqlite:///{tmp_path / 'mlflow.db'}"

    run_id = log_run(
        params={"model": {"location": "block", "train_months": 24}},
        summary=summary,
        windows=windows,
        price_range={
            "low": 0.94,
            "high": 1.06,
            "test_coverage": 0.79,
            "months": 3,
            "street_or_town": {"low": 0.9, "high": 1.1, "test_coverage": 0.78},
        },
        artifacts=[model],
        tags={"git.commit": "abc123"},
        patch="a patch",
        tracking_uri=tracking_uri,
        artifact_location=(tmp_path / "artifacts").as_uri(),
    )

    client = MlflowClient(tracking_uri)
    return client, client.get_run(run_id)


def test_log_run_records_params_summary_metrics_and_tags(logged):
    _, run = logged

    # Params flattened by params.yaml section
    assert run.data.params == {"model.location": "block", "model.train_months": "24"}
    # Summary metrics by estimator and period, good-enough checks as 1/0
    assert run.data.metrics["model.test.log_mae"] == pytest.approx(0.0198, abs=1e-4)
    assert run.data.metrics["baseline.validation.mape"] == pytest.approx(0.1)
    assert run.data.metrics["good_enough.log_mae"] == 1.0
    assert run.data.metrics["good_enough.bias"] == 0.0  # 2% over every time: > 1%
    # The price range shipped, and the coverage it had on the test period
    assert run.data.metrics["price_range.low"] == 0.94
    assert run.data.metrics["price_range.test_coverage"] == 0.79
    assert run.data.metrics["price_range.street_or_town.high"] == 1.1
    assert run.data.tags["git.commit"] == "abc123"


def test_log_run_records_each_backtest_window_as_a_step(logged):
    client, run = logged

    history = client.get_metric_history(run.info.run_id, "window.model.test.mape")

    # One value per backtest window of the period, steps 1, 2, ...
    assert [m.step for m in history] == [1, 2]
    assert [m.value for m in history] == pytest.approx([0.02, 0.02])


def test_log_run_uploads_the_artifacts(logged):
    client, run = logged

    assert [a.path for a in client.list_artifacts(run.info.run_id)] == [
        "model.pkl",
        "uncommitted.patch",
    ]


def test_log_run_keeps_runs_in_one_experiment(logged):
    client, run = logged

    assert client.get_experiment(run.info.experiment_id).name == "hdb-resale"


def git(folder, *command: str) -> str:
    return subprocess.run(
        ["git", *command], cwd=folder, capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def repo(tmp_path):
    """A git repo with one commit: a code file and a pipeline output."""
    git(tmp_path, "init", "-q")
    (tmp_path / "model.py").write_text("months = 24\n")
    (tmp_path / "dvc.lock").write_text("old hashes\n")
    git(tmp_path, "add", ".")
    git(
        tmp_path,
        *["-c", "user.name=Test", "-c", "user.email=test@example.com"],
        *["commit", "-q", "-m", "First"],
    )
    return tmp_path


def test_uncommitted_patch_is_empty_when_nothing_changed(repo):
    assert uncommitted_patch(repo, exclude=["dvc.lock"]) == ""


def test_uncommitted_patch_holds_edits_and_new_files_but_not_excluded_ones(repo):
    (repo / "model.py").write_text("months = 36\n")  # edited
    (repo / "features.py").write_text("new = True\n")  # never added to git
    (repo / "dvc.lock").write_text("new hashes\n")  # excluded: a pipeline output

    patch = uncommitted_patch(repo, exclude=["dvc.lock"])

    assert "+months = 36" in patch
    assert "+new = True" in patch
    assert "dvc.lock" not in patch
    # The real staging area is left as it was: nothing staged
    assert git(repo, "diff", "--cached", "--name-only") == ""


def test_uncommitted_patch_rebuilds_the_working_folder_on_the_commit(repo):
    (repo / "model.py").write_text("months = 36\n")
    (repo / "features.py").write_text("new = True\n")
    patch = uncommitted_patch(repo, exclude=[])

    # Back to the commit, then apply the patch: the run's files again
    git(repo, "checkout", "-q", "--", ".")
    (repo / "features.py").unlink()
    subprocess.run(["git", "apply"], cwd=repo, input=patch, text=True, check=True)

    assert (repo / "model.py").read_text() == "months = 36\n"
    assert (repo / "features.py").read_text() == "new = True\n"


def lock_with_snapshot(md5: str) -> dict:
    """A dvc.lock whose clean stage read a raw snapshot with this hash."""
    deps = [{"path": "src/cli.py", "md5": "c0de"}, {"path": "raw.csv", "md5": md5}]
    return {"stages": {"clean": {"deps": deps}}}


def test_snapshot_tags_report_the_hash_the_pipeline_used():
    tags = snapshot_tags(
        lock_with_snapshot("aaa"), {"outs": [{"md5": "aaa"}]}, "raw.csv"
    )

    assert tags == {"data.snapshot_md5": "aaa", "data.snapshot_recorded": "True"}


def test_snapshot_tags_flag_a_snapshot_dvc_has_not_recorded():
    # A new download, read by the pipeline, but the .dvc file still names the old one
    tags = snapshot_tags(
        lock_with_snapshot("new"), {"outs": [{"md5": "old"}]}, "raw.csv"
    )

    assert tags == {"data.snapshot_md5": "new", "data.snapshot_recorded": "False"}
