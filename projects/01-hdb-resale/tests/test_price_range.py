"""Tests for the price range and its coverage (project ADR-0009)."""

import pandas as pd
import pytest

from hdb_resale.price_range import (
    PriceRange,
    coverage,
    price_range,
    shipped_range,
    summarise,
)


def month(value: str) -> pd.Period:
    return pd.Period(value, freq="M")


def predictions(
    ratios: dict[str, list[float]],
    test_from: str,
    street: dict[str, list[float]] | None = None,
) -> pd.DataFrame:
    """Sales estimated at S$500k, sold at each ratio of it, by month.

    Estimated from their block, except `street`'s; without it, each block sale has a
    twin estimated from its street, so both ranges are the same.
    """
    street = ratios if street is None else street
    rows = [
        {
            "month": month(m),
            "estimate": 500_000.0,
            "resale_price": 500_000.0 * ratio,
            "location_level": level,
            "period": "test" if month(m) >= month(test_from) else "validation",
        }
        for level, by_month in [("block", ratios), ("street", street)]
        for m, values in by_month.items()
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


def test_street_or_town_estimates_get_a_range_from_their_own_errors():
    # Block estimates miss by up to 8%, street estimates by up to 16%
    sales = predictions(
        {"2024-01": NARROW, "2024-02": NARROW},
        test_from="2024-02",
        street={"2024-01": WIDE, "2024-02": WIDE},
    )

    summary = summarise(sales, share=0.8, months=1)

    assert (summary["low"], summary["high"]) == pytest.approx((0.92, 1.08))
    coarse = summary["street_or_town"]
    assert (coarse["low"], coarse["high"]) == pytest.approx((0.84, 1.16))
    # Each kind's range, from its own January errors, holds 9 of its 11 sales
    assert coarse["test_coverage"] == pytest.approx(9 / 11, abs=1e-6)
    assert summary["test_coverage"] == pytest.approx(9 / 11, abs=1e-6)


def test_a_kind_missing_a_month_takes_the_range_of_all_estimates():
    sales = predictions(
        {"2024-01": NARROW, "2024-02": NARROW},
        test_from="2024-02",
        street={"2024-02": WIDE},  # no street estimate in January
    )

    summary = summarise(sales, share=0.8, months=1)

    # February's street range comes from all of January's estimates, all on blocks:
    # ±8%, which holds 5 of February's 11 street sales (spread ±20%)
    assert summary["street_or_town"]["test_coverage"] == pytest.approx(5 / 11, abs=1e-6)
    # The range shipped for March has February's street errors: its own again
    coarse = summary["street_or_town"]
    assert (coarse["low"], coarse["high"]) == pytest.approx((0.84, 1.16))


@pytest.mark.parametrize(
    "level, expected",
    [("block", (0.9, 1.1)), ("street", (0.8, 1.2)), ("town", (0.8, 1.2))],
)
def test_shipped_range_matches_the_estimate_location_level(level, expected):
    shipped = {"low": 0.9, "high": 1.1, "street_or_town": {"low": 0.8, "high": 1.2}}

    assert shipped_range(shipped, level) == PriceRange(*expected)


def test_shipped_range_of_an_older_release_is_one_range_for_all():
    assert shipped_range({"low": 0.9, "high": 1.1}, "town") == PriceRange(0.9, 1.1)
