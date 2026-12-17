"""Smoke test: the pipeline's subcommands, run in dvc.yaml's order on a tiny snapshot.

It checks that every stage runs and writes the files the next one reads, not the
scores: the unit tests check those. It catches what they can't, such as a wrong path,
a params.yaml key that no longer matches, or a subcommand wired to the wrong function.
"""

import json
import pickle
import subprocess
import sys
from datetime import date
from unittest.mock import patch

import pandas as pd
import pytest
import yaml
from fastapi.testclient import TestClient
from mlflow.tracking import MlflowClient

from hdb_resale.cli import main

from factories import make_raw

# Ten months: 3 to train on, 2 windows for each period, the last month incomplete
MONTHS = [f"2017-{m:02d}" for m in range(1, 11)]

# Settings shaped like params.yaml, scaled down to the tiny snapshot
PARAMS = {
    "model": {"location": "block", "lease": "bands", "train_months": 3},
    "baseline": {"recent_months": 3},
    "price_range": {"share": 0.8, "months": 1},
    "backtest": {"n_windows": 2},
}

STAGES = [
    "clean",
    "backtest-baseline",
    "backtest-model",
    "evaluate",
    "price-range",
    "places",
    "train",
    "log",
]


def run(*command: str) -> None:
    """Run `hdb-resale <command>` as the terminal would."""
    with patch.object(sys, "argv", ["hdb-resale", *command]):
        main()


def git(folder, *command: str) -> str:
    return subprocess.run(
        ["git", *command], cwd=folder, capture_output=True, text=True, check=True
    ).stdout.strip()


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A committed project folder: a tiny snapshot, its DVC records, params.yaml.

    MLflow logs to a throwaway store and folder next to it, never to S3.
    """
    folder = tmp_path / "project"
    (folder / "data/raw").mkdir(parents=True)
    sales = [
        {
            "month": month,
            "town": town,
            "street_name": f"{town} ST 1",
            "floor_area_sqm": sqm,
            "resale_price": price,
        }
        for month in MONTHS
        for town, sqm, price in [
            ("ANG MO KIO", 44.0, 230_000.0),
            ("ANG MO KIO", 67.0, 330_000.0),
            ("BEDOK", 44.0, 250_000.0),
            ("BEDOK", 67.0, 360_000.0),
        ]
    ]
    make_raw(*sales).to_csv(folder / "data/raw/resale.csv", index=False)
    (folder / "data/raw/snapshot.json").write_text(
        json.dumps({"accessed_at": "2017-10-05T02:51:21+00:00"})
    )
    (folder / "params.yaml").write_text(yaml.safe_dump(PARAMS))

    # What `dvc add` and `dvc repro` record about the snapshot: the same hash
    snapshot = {"path": "data/raw/resale.csv", "md5": "5a1e"}
    (folder / "data/raw/resale.csv.dvc").write_text(
        yaml.safe_dump({"outs": [{"md5": "5a1e", "path": "resale.csv"}]})
    )
    (folder / "dvc.lock").write_text(
        yaml.safe_dump({"stages": {"clean": {"deps": [snapshot]}}})
    )

    # Data stays out of git, as DVC arranges in the real project
    (folder / ".gitignore").write_text("*.csv\n*.parquet\n")
    git(folder, "init", "-q")
    git(folder, "add", ".")
    git(
        folder,
        *["-c", "user.name=Test", "-c", "user.email=test@example.com"],
        *["commit", "-q", "-m", "Snapshot and settings"],
    )

    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    monkeypatch.setenv(
        "HDB_RESALE_ARTIFACT_LOCATION", (tmp_path / "artifacts").as_uri()
    )
    # The subcommands read and write paths relative to the project folder
    monkeypatch.chdir(folder)
    return folder


@pytest.fixture
def ran(project):
    """The project folder, after running every stage once."""
    for stage in STAGES:
        run(stage)
    return project


def test_pipeline_runs_end_to_end_and_writes_every_output(ran):
    project = ran

    # Each prediction file holds both periods, 2 windows each
    for estimator in ["baseline", "model"]:
        predictions = pd.read_parquet(project / f"data/predictions/{estimator}.parquet")
        assert set(predictions["period"]) == {"validation", "test"}
        assert predictions["month"].nunique() == 4

    # Scores for both estimators and periods, and the good-enough verdict
    summary = json.loads((project / "metrics/summary.json").read_text())
    assert set(summary) == {"model", "baseline", "good_enough"}
    assert (project / "metrics/windows.csv").exists()

    # The range to ship, as multiples of the estimate, and its coverage per test month
    shipped = json.loads((project / "metrics/price_range.json").read_text())
    assert shipped["low"] <= shipped["high"]
    assert len(shipped["test_coverage_by_month"]) == 2

    # The table the API looks places up in
    places = json.loads((project / "models/places.json").read_text())
    assert set(places) == {"ANG MO KIO ST 1", "BEDOK ST 1"}

    # The shipped model loads and estimates a flat it hasn't seen the price of
    with open(project / "models/model.pkl", "rb") as f:
        model = pickle.load(f)
    # A flat from the latest month, as a buyer would ask (older months are unknown)
    flats = pd.read_parquet(project / "data/interim/resale.parquet").tail(1)
    assert model.predict(flats.drop(columns="resale_price")).iloc[0] > 0


def test_serve_answers_from_what_the_pipeline_wrote(ran):
    # The sales' leases had 61 years left: set a start year that leaves as many today
    places = json.loads((ran / "models/places.json").read_text())
    places["BEDOK ST 1"]["blocks"]["406"] = date.today().year - 37
    (ran / "models/places.json").write_text(json.dumps(places))

    # Everything but the network: uvicorn is handed the app, and we call it directly
    with patch("uvicorn.run") as start:
        run("serve", "--port", "8123")
    # This machine only, unless told otherwise
    assert start.call_args.kwargs == {
        "host": "127.0.0.1",
        "port": 8123,
        "access_log": False,
    }
    reply = TestClient(start.call_args.args[0]).post(
        "/estimate",
        json={
            "block": "406",
            "street": "BEDOK ST 1",
            "flat_type": "2 ROOM",
            "flat_model": "Improved",
            "floor": 11,
            "floor_area_sqm": 44,
        },
    )

    assert reply.json()["estimate"] == 250_000
    assert reply.json()["model"] == {
        "trained_up_to": "2017-09",
        "data_as_of": "2017-10-05",
    }


def test_log_records_the_run_and_writes_its_receipt(ran):
    project = ran

    receipt = json.loads((project / "metrics/mlflow_run.json").read_text())
    run_ = MlflowClient().get_run(receipt["mlflow_run_id"])

    # Where the run came from: this commit, no edits (outputs don't count), the data
    assert run_.data.tags["git.commit"] == git(project, "rev-parse", "HEAD")
    assert run_.data.tags["git.uncommitted_changes"] == "False"
    assert run_.data.tags["data.snapshot_md5"] == "5a1e"
    assert run_.data.tags["data.snapshot_recorded"] == "True"
    assert run_.data.params["model.train_months"] == "3"
    # No patch: nothing was uncommitted
    artifacts = {a.path for a in MlflowClient().list_artifacts(run_.info.run_id)}
    assert artifacts == {
        "model.pkl",
        "summary.json",
        "windows.csv",
        "price_range.json",
    }
