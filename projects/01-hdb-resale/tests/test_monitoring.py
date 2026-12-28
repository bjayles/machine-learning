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
    live_release,
    live_sales,
    market_move,
    revisions,
    scores,
    segments,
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


def test_scores_say_where_prices_fall_against_the_range():
    sales = sales_table(
        ("2026-10", 100, 100, "block"),  # exact: inside
        ("2026-10", 120, 100, "block"),  # 20% above the estimate: above the range
        ("2026-10", 80, 100, "street"),  # 20% below: below the range
        ("2026-10", 105, 100, "street"),  # inside
        ("2026-11", 95, 100, "block"),  # inside
    )

    table = scores(sales)

    october = table.loc[pd.Period("2026-10", freq="M")]
    assert october["sales"] == 4
    assert (october["coverage"], october["below_range"], october["above_range"]) == (
        0.5,
        0.25,
        0.25,
    )
    november = table.loc[pd.Period("2026-11", freq="M")]
    assert november["mdape"] == pytest.approx(5 / 95)
    assert november["mae"] == 5
    assert november["bias"] < 0  # sold below the estimate: estimates too high


def test_segments_score_each_group_separately():
    sales = sales_table(
        ("2026-10", 100, 100, "block"),
        ("2026-10", 120, 100, "street"),
    ).assign(flat_type="4 ROOM", town="BEDOK")

    table = segments(sales)

    rows = {(r.group, r.value): r for r in table.itertuples()}
    assert set(rows) == {
        ("flat_type", "4 ROOM"),
        ("location_level", "block"),
        ("location_level", "street"),
        ("town", "BEDOK"),
    }
    assert (
        rows["location_level", "block"].sales,
        rows["location_level", "block"].coverage,
    ) == (1, 1.0)
    assert rows["location_level", "street"].coverage == 0.0
    assert rows["town", "BEDOK"].sales == 2


def test_market_move_is_the_change_in_median_price_per_sqm():
    cleaned = pd.DataFrame(
        {
            "month": [pd.Period(m, freq="M") for m in ["2026-10", "2026-11"]],
            "resale_price": [500_000.0, 525_000.0],
            "floor_area_sqm": [100.0, 100.0],
        }
    )

    move = market_move(cleaned)

    assert pd.isna(move.iloc[0])  # nothing to compare the first month with
    assert move.iloc[1] == pytest.approx(0.05)


def test_backtest_sales_use_the_range_known_before_each_month():
    months = [pd.Period(m, freq="M") for m in ["2026-08", "2026-09", "2026-10"]]
    predictions = pd.DataFrame(
        {
            "month": months * 2,
            "resale_price": [110.0, 90.0, 100.0, 120.0, 80.0, 100.0],
            "estimate": [100.0] * 6,
            "location_level": ["block"] * 3 + ["street"] * 3,
            "period": ["validation", "test", "test"] * 2,
        }
    )

    test = backtest_sales(predictions, share=0.8, months=1)

    # September's range comes from August alone, October's from September, each
    # from the errors of its own kind: block 1.1 then 0.9, street 1.2 then 0.8
    assert list(test["month"]) == months[1:] * 2
    assert list(test["low"]) == pytest.approx([1.1, 0.9, 1.2, 0.8])
    assert list(test["high"]) == pytest.approx([1.1, 0.9, 1.2, 0.8])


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

    shipped = {"low": 0.9, "high": 1.1, "street_or_town": {"low": 0.8, "high": 1.2}}

    live = live_sales(FixedModel(), shipped, cleaned)

    # After its training data (2017-02), before the month still filling up (2017-05)
    assert sorted(live["month"].astype(str).unique()) == ["2017-03", "2017-04"]
    assert (live["estimate"] == 100.0).all()
    assert (live["location_level"] == "street").all()
    # Estimated from the street: the street-or-town range
    assert (live["low"] == 0.8).all() and (live["high"] == 1.2).all()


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
            "bias": [0.004],
            "coverage": [0.78],
            "market_move": [0.012],
        }
    )
    changes = pd.DataFrame({"month": ["2026-09"], "added": [3], "removed": [1]})

    text = summary(live, changes)

    assert "| 2026-11 | 2,105 | 4.5% | +0.4% | 78.0% | +1.2% |" in text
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
        lambda *args: {"rev-parse": "", "tag": "hdb-resale_17.02.0\n"}.get(
            args[0], json.dumps({"low": 0.9, "high": 1.1})
        ),
    )

    monitoring.run("base")

    record = pd.read_csv("monitoring/record.csv", dtype={"month": str})
    assert list(record["month"]) == ["2017-03", "2017-04"]
    assert set(record["model_data_to"]) == {"2017-02"}
    assert set(record["release"]) == {"hdb-resale_17.02.0"}
    assert set(record["data_accessed"]) == {"2017-05-20"}
    by_group = pd.read_csv("monitoring/segments.csv", dtype={"month": str})
    assert set(by_group["group"]) == {"location_level", "flat_type", "town"}
    assert set(by_group["month"]) == {"2017-03", "2017-04"}
    assert (tmp_path / "monitoring/error.png").stat().st_size > 0
    assert (tmp_path / "monitoring/coverage.png").stat().st_size > 0

    # A second run the same month adds nothing
    files["models/model.pkl"].seek(0)
    files["data/raw/resale.csv"].seek(0)
    monitoring.run("base")
    assert len(pd.read_csv("monitoring/record.csv")) == 2


def test_live_release_is_the_latest_one_made_from_that_month():
    tags = ["hdb-resale_26.09.0", "hdb-resale_26.09.2", "hdb-resale_26.11.0"]

    assert live_release(tags, "2026-09") == "hdb-resale_26.09.2"
    assert live_release(tags, "2026-10") == ""
