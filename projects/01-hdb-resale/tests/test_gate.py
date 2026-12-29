"""Tests for the model-quality gate (project ADR-0008)."""

import json

import pytest

from hdb_resale import gate
from hdb_resale.gate import (
    TOLERANCE,
    Check,
    checks,
    model_changes,
    other_snapshot,
    stale,
    verdict,
)

# `dvc status --json` on a machine without the data: every file is missing
MISSING_DATA = {
    "train": [
        {"changed deps": {"data/interim/resale.parquet": "deleted"}},
        {"changed outs": {"models/model.pkl": "not in cache"}},
    ],
    "data/raw/resale.csv.dvc": [
        {"changed outs": {"data/raw/resale.csv": "not in cache"}}
    ],
}

COMMITTED = {"src/hdb_resale/train.py", "params.yaml", "metrics/summary.json"}


def summary(validation_log_mae: float = 0.0377, good_enough: bool = True) -> dict:
    """A metrics/summary.json reduced to what the gate reads."""
    return {
        "model": {"validation": {"log_mae": validation_log_mae}},
        "good_enough": {"log_mae": good_enough, "bias": True, "all": good_enough},
    }


def by_name(results: list[Check]) -> dict[str, Check]:
    return {check.name: check for check in results}


def run_checks(
    candidate: dict,
    *,
    stale_changes: tuple[str, ...] = (),
    data_changed: bool = False,
    changed_files: tuple[str, ...] = (),
) -> dict[str, Check]:
    return by_name(
        checks(
            candidate,
            summary(),
            stale_changes=list(stale_changes),
            data_changed=data_changed,
            changed_files=list(changed_files),
        )
    )


def test_stale_ignores_data_missing_from_this_machine():
    assert stale(MISSING_DATA, COMMITTED) == []


def test_stale_ignores_an_experiments_files_left_on_this_laptop():
    # After pulling CI's results, the local model is still the last draft's
    status = {
        "log": [{"changed deps": {"models/model.pkl": "modified"}}],
        "evaluate": [{"changed deps": {"data/predictions/model.parquet": "modified"}}],
    }

    assert stale(status, COMMITTED) == []


def test_results_from_another_snapshot_are_reported():
    lock = {
        "stages": {
            "clean": {"deps": [{"path": "data/raw/resale.csv", "md5": "old"}]},
            "train": {"deps": [{"path": "data/interim/resale.parquet", "md5": "x"}]},
        }
    }

    assert other_snapshot(lock, "old") == []
    assert other_snapshot(lock, "new") == [
        "clean: data/raw/resale.csv is another snapshot"
    ]


def test_stale_reports_changed_code_params_metrics_and_commands():
    status = {
        "train": [
            {
                "changed deps": {
                    "data/interim/resale.parquet": "deleted",
                    "src/hdb_resale/train.py": "modified",
                    "params.yaml": {"model": "modified"},
                }
            }
        ],
        "evaluate": [{"changed outs": {"metrics/summary.json": "modified"}}],
        "log": ["changed command"],
    }

    assert stale(status, COMMITTED) == [
        "train: src/hdb_resale/train.py modified",
        "train: params.yaml (model) modified",
        "evaluate: metrics/summary.json modified",
        "log: changed command",
    ]


def test_model_changes_are_code_params_and_stages_not_data_or_metrics():
    changed = [
        "data/raw/resale.csv.dvc",
        "dvc.lock",
        "metrics/summary.json",
        "src/hdb_resale/models.py",
        "params.yaml",
        "dvc.yaml",
    ]

    assert model_changes(changed) == [
        "src/hdb_resale/models.py",
        "params.yaml",
        "dvc.yaml",
    ]


def test_a_fresh_unchanged_model_passes_every_check():
    results = run_checks(summary())

    assert all(check.passed for check in results.values())
    assert list(results) == ["fresh", "no regression", "good enough"]


def test_stale_metrics_fail_and_say_what_changed():
    results = run_checks(
        summary(), stale_changes=("train: params.yaml (model) modified",)
    )

    assert not results["fresh"].passed
    assert "params.yaml" in results["fresh"].detail
    assert not results["fresh"].overridable


@pytest.mark.parametrize(
    ("worse_by", "passes"),
    [(TOLERANCE - 0.0001, True), (TOLERANCE + 0.0001, False)],
)
def test_a_regression_fails_beyond_the_tolerance_only(worse_by, passes):
    results = run_checks(summary(validation_log_mae=0.0377 + worse_by))

    assert results["no regression"].passed is passes
    assert results["no regression"].overridable


def test_a_model_below_the_threshold_fails_and_names_the_condition():
    results = run_checks(summary(good_enough=False))

    assert not results["good enough"].passed
    assert "log_mae" in results["good enough"].detail


def test_a_data_refresh_skips_the_regression_check():
    # Worse on new data: not comparable with main's score, so not a failure
    results = run_checks(
        summary(validation_log_mae=0.05),
        data_changed=True,
        changed_files=("data/raw/resale.csv.dvc", "dvc.lock", "metrics/summary.json"),
    )

    assert results["no regression"].passed
    assert "skipped" in results["no regression"].detail
    assert results["one change at once"].passed


def test_a_data_refresh_mixed_with_model_changes_fails():
    results = run_checks(
        summary(),
        data_changed=True,
        changed_files=("data/raw/resale.csv.dvc", "params.yaml"),
    )

    assert not results["one change at once"].passed
    assert "params.yaml" in results["one change at once"].detail
    assert not results["one change at once"].overridable


def test_verdict_passes_only_when_every_check_passes():
    assert verdict([Check("a", True, ""), Check("b", True, "")])
    assert not verdict([Check("a", True, ""), Check("b", False, "", overridable=True)])


def test_a_reason_accepts_overridable_failures_only():
    regression = Check("no regression", False, "", overridable=True)
    stale_metrics = Check("fresh", False, "")

    assert verdict([regression], "simpler, explainable model")
    assert not verdict([regression, stale_metrics], "simpler, explainable model")


def test_a_blank_reason_accepts_nothing():
    regression = Check("no regression", False, "", overridable=True)

    assert not verdict([regression], "   ")


def fake_repo(monkeypatch, tmp_path, *, candidate: dict, data_changed: bool = False):
    """A project folder with this change's files, and fake git and dvc answers."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "metrics").mkdir()
    (tmp_path / "metrics/summary.json").write_text(json.dumps(candidate))
    (tmp_path / "data/raw").mkdir(parents=True)
    (tmp_path / "data/raw/resale.csv.dvc").write_text("outs:\n- md5: new\n")
    (tmp_path / "dvc.lock").write_text(
        "stages: {clean: {deps: [{path: data/raw/resale.csv, md5: new}]}}"
    )
    answers = {
        ("git", "ls-files"): "params.yaml\nmetrics/summary.json\n",
        ("git", "show", "origin/main:./metrics/summary.json"): json.dumps(summary()),
        ("git", "show", "origin/main:./data/raw/resale.csv.dvc"): (
            f"outs:\n- md5: {'old' if data_changed else 'new'}\n"
        ),
        ("dvc", "status", "--json"): json.dumps(MISSING_DATA),
        ("git", "diff", "--name-only", "--relative", "origin/main...HEAD"): (
            "params.yaml\nmetrics/summary.json\n"
        ),
    }
    monkeypatch.setattr(gate, "_run", lambda *command: answers[command])


def test_run_prints_each_check_and_passes(monkeypatch, tmp_path, capsys):
    fake_repo(monkeypatch, tmp_path, candidate=summary())

    gate.run("origin/main", None)

    printed = capsys.readouterr().out
    assert "pass  fresh: dvc.lock matches" in printed
    assert "Gate: passed" in printed


def test_run_exits_1_on_failure_unless_a_reason_accepts_it(
    monkeypatch, tmp_path, capsys
):
    fake_repo(monkeypatch, tmp_path, candidate=summary(validation_log_mae=0.05))

    with pytest.raises(SystemExit) as failed:
        gate.run("origin/main", None)
    assert failed.value.code == 1

    gate.run("origin/main", "simpler, explainable model")
    assert "Accepted: simpler, explainable model" in capsys.readouterr().out
