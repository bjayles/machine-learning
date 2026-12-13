"""Tests for logging a pipeline run to MLflow (project ADR-0007)."""

import pandas as pd
import pytest
from mlflow.tracking import MlflowClient

from hdb_resale.evaluate import evaluate
from hdb_resale.tracking import log_run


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
        artifacts=[model],
        tags={"git.commit": "abc123"},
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
    assert run.data.tags["git.commit"] == "abc123"


def test_log_run_records_each_backtest_window_as_a_step(logged):
    client, run = logged

    history = client.get_metric_history(run.info.run_id, "window.model.test.mape")

    # One value per backtest window of the period, steps 1, 2, ...
    assert [m.step for m in history] == [1, 2]
    assert [m.value for m in history] == pytest.approx([0.02, 0.02])


def test_log_run_uploads_the_artifacts(logged):
    client, run = logged

    assert [a.path for a in client.list_artifacts(run.info.run_id)] == ["model.pkl"]


def test_log_run_keeps_runs_in_one_experiment(logged):
    client, run = logged

    assert client.get_experiment(run.info.experiment_id).name == "hdb-resale"
