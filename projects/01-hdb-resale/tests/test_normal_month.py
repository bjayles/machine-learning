"""Tests for the normal-month check (project ADR-0013)."""

import pandas as pd
import pytest

from hdb_resale import normal_month
from hdb_resale.gate import Check
from hdb_resale.normal_month import checks

MONTHS = [f"2026-{month:02d}" for month in range(1, 13)] + ["2027-01"]


def windows(
    newest_sales: int = 2000,
    newest_log_mae: float = 0.042,
    before_log_mae: float = 0.041,
) -> pd.DataFrame:
    """metrics/windows.csv reduced to what the check reads: 13 months of the model.

    The 12 months before the newest have 2,000 sales each (median 2,000). A baseline
    row with absurd values checks that only the model's windows count.
    """
    rows = [
        {"estimator": "model", "month": month, "sales": 2000, "log_mae": 0.04}
        for month in MONTHS
    ]
    rows[-2]["log_mae"] = before_log_mae
    rows[-1].update(sales=newest_sales, log_mae=newest_log_mae)
    rows.append(
        {"estimator": "baseline", "month": "2027-02", "sales": 1, "log_mae": 0.9}
    )
    # Shuffled, as nothing guarantees the file's order
    return pd.DataFrame(rows).sample(frac=1, random_state=0)


def run_checks(
    *, coverage: float = 0.79, rows: int = 250_000, previous_rows: int = 249_000, **kw
) -> dict[str, Check]:
    results = checks(
        windows(**kw),
        {"test_coverage_by_month": {"2027-01": coverage}},
        {"rows": rows},
        {"rows": previous_rows},
    )
    return {check.name: check for check in results}


def test_a_month_like_the_previous_ones_passes_every_rule():
    results = run_checks()

    assert list(results) == ["data volume", "nothing lost", "error", "coverage"]
    assert all(check.passed for check in results.values())


@pytest.mark.parametrize(
    ("sales", "passed"),
    [(999, False), (1000, True), (3000, True), (3001, False)],
)
def test_data_volume_must_be_within_half_and_one_and_a_half_times_the_median(
    sales, passed
):
    assert run_checks(newest_sales=sales)["data volume"].passed is passed


def test_a_snapshot_with_fewer_rows_than_mains_is_unusual():
    assert not run_checks(rows=248_999, previous_rows=249_000)["nothing lost"].passed
    assert run_checks(rows=249_000, previous_rows=249_000)["nothing lost"].passed


@pytest.mark.parametrize(
    ("newest", "before", "passed"),
    [
        (0.045, 0.040, True),  # a jump of exactly 0.005
        (0.0451, 0.040, False),  # just over
        (0.049, 0.046, True),  # high, but under the bar and a small jump
        (0.051, 0.050, False),  # a small jump, but over the bar
        (0.030, 0.045, True),  # getting better is always fine
    ],
)
def test_error_must_stay_under_the_bar_and_not_jump(newest, before, passed):
    result = run_checks(newest_log_mae=newest, before_log_mae=before)["error"]
    assert result.passed is passed


@pytest.mark.parametrize(
    ("coverage", "passed"),
    [(0.749, False), (0.75, True), (0.85, True), (0.851, False)],
)
def test_coverage_must_stay_between_75_and_85_percent(coverage, passed):
    assert run_checks(coverage=coverage)["coverage"].passed is passed


def test_run_exits_1_when_the_month_is_unusual(tmp_path, monkeypatch, capsys):
    # The files the check reads, laid out as in the project; main's record from git
    monkeypatch.chdir(tmp_path)
    (tmp_path / "metrics").mkdir()
    (tmp_path / "data/raw").mkdir(parents=True)
    windows(newest_sales=100).to_csv("metrics/windows.csv", index=False)
    (tmp_path / "metrics/price_range.json").write_text(
        '{"test_coverage_by_month": {"2027-01": 0.79}}'
    )
    (tmp_path / "data/raw/snapshot.json").write_text('{"rows": 250000}')

    class Git:
        stdout = '{"rows": 249000}'

    monkeypatch.setattr(normal_month.subprocess, "run", lambda *a, **kw: Git)

    with pytest.raises(SystemExit) as exit_:
        normal_month.run("origin/main")

    assert exit_.value.code == 1
    printed = capsys.readouterr().out
    assert "FAIL  data volume" in printed
    assert "unusual, needs a human" in printed
