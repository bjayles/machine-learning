"""Tests for monitoring: scoring the deployed model on new months, and HDB's revisions.

Small hand-made tables, so each expected number can be checked by eye.
"""

import json
import pickle
from contextlib import nullcontext
from io import BytesIO, StringIO

import pandas as pd
import pytest

from hdb_resale import monitoring
from hdb_resale.monitoring import (
    backtest_sales,
    live_sales,
    revisions,
    scores,
    summary,
    update,
)

from factories import make_clean, make_raw


def sales_table(*rows: tuple) -> pd.DataFrame:
    """Rows of (month, price, estimate, level), with a range of -10% to +10%."""
    return pd.DataFrame(
        [
            {
                "month": pd.Period(month, freq="M"),
                "resale_price": price,
                "estimate": estimate,
                "location_level": level,
                "low": 0.9,
                "high": 1.1,
            }
            for month, price, estimate, level in rows
        ]
    )


def test_scores_count_prices_inside_the_range_per_month_and_level():
    sales = sales_table(
        ("2026-10", 100, 100, "block"),  # exact: inside
        ("2026-10", 120, 100, "block"),  # 20% above: outside
        ("2026-10", 105, 100, "street"),  # inside
        ("2026-11", 95, 100, "block"),  # inside
    )

    table = scores(sales)

    october = table.loc[pd.Period("2026-10", freq="M")]
    assert october["sales"] == 3
    assert october["coverage"] == pytest.approx(2 / 3)
    assert (october["sales_block"], october["coverage_block"]) == (2, 0.5)
    assert (october["sales_street"], october["coverage_street"]) == (1, 1.0)
    # No sale at town level: no coverage to report
    assert october["sales_town"] == 0
    assert pd.isna(october["coverage_town"])
    assert table.loc[pd.Period("2026-11", freq="M"), "mdape"] == pytest.approx(5 / 95)


def test_backtest_sales_use_the_range_known_before_each_month():
    months = [pd.Period(m, freq="M") for m in ["2026-08", "2026-09", "2026-10"]]
    predictions = pd.DataFrame(
        {
            "month": months,
            "resale_price": [110.0, 90.0, 100.0],
            "estimate": [100.0, 100.0, 100.0],
            "period": ["validation", "test", "test"],
        }
    )

    test = backtest_sales(predictions, share=0.8, months=1)

    # September's range comes from August alone (ratio 1.1), October's from September
    assert list(test["month"]) == months[1:]
    assert list(test["low"]) == pytest.approx([1.1, 0.9])
    assert list(test["high"]) == pytest.approx([1.1, 0.9])


class FixedModel:
    """A deployed model trained up to `latest_month_`: estimates S$100, at street level."""

    latest_month_ = pd.Period("2017-02", freq="M")

    def predict(self, test: pd.DataFrame) -> pd.Series:
        assert "resale_price" not in test.columns  # no peeking at the answers
        return pd.Series(100.0, index=test.index)

    def location_level(self, test: pd.DataFrame) -> pd.Series:
        return pd.Series("street", index=test.index)


def test_live_sales_are_the_complete_months_the_model_never_saw():
    cleaned = make_clean(["2017-01", "2017-02", "2017-03", "2017-04", "2017-05"])

    live = live_sales(FixedModel(), 0.9, 1.1, cleaned)

    # After its training data (2017-02), before the month still filling up (2017-05)
    assert sorted(live["month"].astype(str).unique()) == ["2017-03", "2017-04"]
    assert (live["estimate"] == 100.0).all()
    assert (live["location_level"] == "street").all()
    assert (live["low"] == 0.9).all() and (live["high"] == 1.1).all()


def test_revisions_count_rows_added_and_removed_in_past_months_only():
    old = make_raw(
        {"month": "2026-09", "resale_price": 500_000.0},
        {"month": "2026-09", "resale_price": 600_000.0},
        {"month": "2026-10"},  # the month still filling up
    )
    new = make_raw(
        {"month": "2026-09", "resale_price": 500_000.0},
        {"month": "2026-09", "resale_price": 610_000.0},  # a price corrected
        {"month": "2026-10"},
        {"month": "2026-10"},  # a new sale in the open month: not a revision
        {"month": "2026-11"},
    )

    changes = revisions(old, new)

    assert changes.to_dict("records") == [
        {"month": "2026-09", "added": 1, "removed": 1}
    ]
    assert revisions(old, old).empty


def test_update_never_rescores_a_month_already_recorded():
    record = pd.DataFrame({"month": ["2026-10"], "log_mae": [0.04]})
    live = pd.DataFrame({"month": ["2026-10", "2026-11"], "log_mae": [0.09, 0.05]})

    updated = update(record, live)

    assert updated.to_dict("records") == [
        {"month": "2026-10", "log_mae": 0.04},
        {"month": "2026-11", "log_mae": 0.05},
    ]
    assert update(record.iloc[:0], live).equals(live)


def test_summary_lists_the_months_and_the_revisions():
    live = pd.DataFrame(
        {
            "month": ["2026-11"],
            "sales": [2105],
            "log_mae": [0.0453],
            "coverage": [0.78],
            "sales_street": [40],
            "sales_town": [2],
        }
    )
    changes = pd.DataFrame({"month": ["2026-09"], "added": [3], "removed": [1]})

    text = summary(live, changes)

    assert "| 2026-11 | 2,105 | 4.5% | 78.0% | 42 sales |" in text
    assert "| 2026-09 | 3 | 1 |" in text
    assert "none" in summary(live.iloc[:0], changes.iloc[:0])


def test_run_records_the_live_months_and_draws_the_figures(tmp_path, monkeypatch):
    # The project as the monthly job leaves it: a new snapshot, cleaned, backtested
    monkeypatch.chdir(tmp_path)
    months = [f"2017-{m:02d}" for m in range(1, 6)]
    raw = make_raw(*[{"month": m} for m in months for _ in range(3)])
    for folder in ["data/raw", "data/interim", "data/predictions"]:
        (tmp_path / folder).mkdir(parents=True)
    raw.to_csv("data/raw/resale.csv", index=False)
    cleaned = make_clean(months, rows_per_month=3)
    cleaned.to_parquet("data/interim/resale.parquet")
    predictions = cleaned[cleaned["month"] <= pd.Period("2017-04", freq="M")].assign(
        estimate=cleaned["resale_price"] * 1.02,
        location_level="block",
        period=lambda d: d["month"].map(
            lambda m: "test" if m >= pd.Period("2017-03", freq="M") else "validation"
        ),
    )
    predictions.to_parquet("data/predictions/model.parquet")
    (tmp_path / "data/raw/snapshot.json").write_text(
        json.dumps({"accessed_at": "2017-05-20T02:00:00+00:00"})
    )
    (tmp_path / "params.yaml").write_text("price_range:\n  share: 0.8\n  months: 1\n")

    # What `base` had: the deployed model, its range, the previous snapshot
    old_raw = raw[raw["month"] <= "2017-03"]
    files = {
        "models/model.pkl": BytesIO(pickle.dumps(FixedModel())),
        "data/raw/resale.csv": StringIO(old_raw.to_csv(index=False)),
    }
    monkeypatch.setattr(
        monitoring, "_dvc_open", lambda path, rev, mode="rb": nullcontext(files[path])
    )
    monkeypatch.setattr(
        monitoring,
        "_git",
        lambda *args: (
            "" if args[0] == "rev-parse" else json.dumps({"low": 0.9, "high": 1.1})
        ),
    )

    monitoring.run("base")

    record = pd.read_csv("monitoring/record.csv", dtype={"month": str})
    assert list(record["month"]) == ["2017-03", "2017-04"]
    assert set(record["model_data_to"]) == {"2017-02"}
    assert set(record["data_accessed"]) == {"2017-05-20"}
    assert (tmp_path / "monitoring/error.png").stat().st_size > 0
    assert (tmp_path / "monitoring/coverage.png").stat().st_size > 0

    # A second run the same month adds nothing
    files["models/model.pkl"].seek(0)
    files["data/raw/resale.csv"].seek(0)
    monitoring.run("base")
    assert len(pd.read_csv("monitoring/record.csv")) == 2
