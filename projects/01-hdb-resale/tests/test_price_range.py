"""Tests for the price range and its coverage (project ADR-0009)."""

import pandas as pd
import pytest

from hdb_resale.price_range import coverage, price_range, summarise


def month(value: str) -> pd.Period:
    return pd.Period(value, freq="M")


def predictions(ratios: dict[str, list[float]], test_from: str) -> pd.DataFrame:
    """Sales estimated at S$500k, sold at each ratio of it, by month."""
    rows = [
        {
            "month": month(m),
            "estimate": 500_000.0,
            "resale_price": 500_000.0 * ratio,
            "period": "test" if month(m) >= month(test_from) else "validation",
        }
        for m, values in ratios.items()
        for ratio in values
    ]
    return pd.DataFrame(rows)


# 11 sales from 10% below the estimate to 10% above, in steps of 2%: the 10th and 90th
# percentiles fall exactly on the 2nd and 10th ones, -8% and +8%
NARROW = [0.90 + 0.02 * i for i in range(11)]
# The same, twice as spread out: -16% and +16%
WIDE = [0.80 + 0.04 * i for i in range(11)]


def test_price_range_keeps_the_middle_share_of_the_ratios():
    sales = predictions({"2024-01": NARROW}, test_from="2024-02")

    low, high = price_range(sales, share=0.8, months=1, before=month("2024-02"))

    assert low == pytest.approx(0.92)
    assert high == pytest.approx(1.08)


def test_price_range_uses_only_the_months_just_before():
    # Older (2024-01) and later (2024-03 on) errors are wider: none may leak in
    sales = predictions(
        {"2024-01": WIDE, "2024-02": NARROW, "2024-03": WIDE, "2024-04": WIDE},
        test_from="2024-03",
    )

    low, high = price_range(sales, share=0.8, months=1, before=month("2024-03"))

    assert (low, high) == pytest.approx((0.92, 1.08))


def test_price_range_refuses_a_missing_month():
    sales = predictions({"2024-01": NARROW, "2024-03": NARROW}, test_from="2024-03")

    with pytest.raises(ValueError, match="each of the 3 months"):
        price_range(sales, share=0.8, months=3, before=month("2024-04"))


def test_coverage_checks_each_test_month_against_the_range_before_it():
    sales = predictions(
        {"2024-01": NARROW, "2024-02": WIDE, "2024-03": WIDE}, test_from="2024-02"
    )

    by_month = coverage(sales, share=0.8, months=1)

    # 2024-02: range ±8% from January, holds -8% to +8% in steps of 4%: 5 of 11
    # 2024-03: range ±16% from February, holds all but the two extremes: 9 of 11
    assert list(by_month.index) == [month("2024-02"), month("2024-03")]
    assert by_month.to_list() == pytest.approx([5 / 11, 9 / 11])


def test_summarise_ships_the_range_from_the_latest_months():
    sales = predictions({"2024-01": NARROW, "2024-02": WIDE}, test_from="2024-02")

    summary = summarise(sales, share=0.8, months=1)

    assert summary["latest_month"] == "2024-02"
    assert (summary["low"], summary["high"]) == pytest.approx((0.84, 1.16))
    assert summary["test_coverage"] == pytest.approx(5 / 11, abs=1e-6)
    assert summary["test_coverage_by_month"] == {
        "2024-02": pytest.approx(5 / 11, abs=1e-6)
    }
