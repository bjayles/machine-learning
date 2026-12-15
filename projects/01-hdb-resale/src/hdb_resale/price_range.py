"""Price range: how far real resale prices usually land from the estimate (ADR-0009).

The range is read off the model's recent backtest errors, as the ratio resale price /
estimate (1.05 = sold 5% above the estimate). For a share of 80%, it keeps the middle
80% of those ratios: an estimate times its lowest and highest ratio gives the range.

It is refreshed every month from the latest months' errors, as the model is retrained
every month. Its coverage is measured the same way: each test month is checked against
the range known just before it, never against its own errors.
"""

from typing import NamedTuple

import pandas as pd


class PriceRange(NamedTuple):
    """The range as multiples of the estimate: 0.94 to 1.06 is -6% to +6%."""

    low: float
    high: float


def price_range(
    predictions: pd.DataFrame, share: float, months: int, before: pd.Period
) -> PriceRange:
    """The range known just before a month, from the errors of the months leading to it.

    Args:
        predictions: `backtest()` output: `month`, `resale_price` and `estimate`.
        share: The share of resale prices the range is meant to contain (0.8 = 80%).
        months: How many months of errors to use.
        before: The month the range is for; only earlier months are used.

    Raises:
        ValueError: If any of the `months` months before it has no estimates.
    """
    recent = predictions[
        (predictions["month"] < before) & (predictions["month"] >= before - months)
    ]
    if recent["month"].nunique() < months:
        raise ValueError(
            f"The range for {before} needs estimates for each of the {months} months"
            f" before it, found {recent['month'].nunique()}"
        )
    ratios = recent["resale_price"] / recent["estimate"]
    # Leave out the same share of sales on each side: 10% and 10% for a share of 80%
    left_out = (1 - share) / 2
    return PriceRange(ratios.quantile(left_out), ratios.quantile(1 - left_out))


def coverage(predictions: pd.DataFrame, share: float, months: int) -> pd.Series:
    """The share of resale prices inside the range, for each month of the test period.

    Args:
        predictions: `backtest_periods()` output. The first test months' ranges come
            from the validation months just before them.
        share: As in `price_range()`.
        months: As in `price_range()`.

    Returns:
        One share per test month, in order (0.79 = 79% of prices inside the range).
    """
    test = predictions[predictions["period"] == "test"]
    inside = {}
    for month, sales in test.groupby("month"):
        low, high = price_range(predictions, share, months, before=month)
        ratios = sales["resale_price"] / sales["estimate"]
        inside[month] = ratios.between(low, high).mean()
    return pd.Series(inside, name="coverage")


def summarise(predictions: pd.DataFrame, share: float, months: int) -> dict:
    """The range to ship, for the month after the latest estimates, and its coverage.

    Returns:
        The settings, the range (`low`, `high`, as multiples of the estimate), the
        latest month of errors it comes from, and its test coverage: the average over
        the test months, and month by month.
    """
    latest = predictions["month"].max()
    low, high = price_range(predictions, share, months, before=latest + 1)
    by_month = coverage(predictions, share, months)
    return {
        "share": share,
        "months": months,
        "latest_month": str(latest),
        "low": round(float(low), 6),
        "high": round(float(high), 6),
        "test_coverage": round(float(by_month.mean()), 6),
        "test_coverage_by_month": {
            str(month): round(float(value), 6) for month, value in by_month.items()
        },
    }
