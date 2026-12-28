"""Price range: how far real resale prices usually land from the estimate (ADR-0009).

The range is read off the model's recent backtest errors, as the ratio resale price /
estimate (1.05 = sold 5% above the estimate). For a share of 80%, it keeps the middle
80% of those ratios: an estimate times its lowest and highest ratio gives the range.

Estimates that rest on a street or a town, because their block has no recent sale, are
less precise: they get a range of their own, from their own errors (ADR-0014). Both
ranges use the same share and months.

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


def kind(location_level: pd.Series) -> pd.Series:
    """Which range each estimate gets: "block", or "street_or_town" for the rest."""
    return location_level.where(location_level == "block", "street_or_town")


def ranges(
    predictions: pd.DataFrame, share: float, months: int, before: pd.Period
) -> dict[str, PriceRange]:
    """Each kind's range known just before a month, from that kind's own errors.

    A kind with no estimate in one of those months (say, every block had a recent
    sale) takes the range of all estimates together.

    Args:
        predictions: As in `price_range()`, with `location_level`.
        share: As in `price_range()`.
        months: As in `price_range()`.
        before: As in `price_range()`.
    """
    kinds = kind(predictions["location_level"])
    window = predictions["month"].between(before - months, before - 1)
    found = {}
    for name in ("block", "street_or_town"):
        own = predictions[kinds == name]
        complete = own.loc[window, "month"].nunique() == months
        found[name] = price_range(
            own if complete else predictions, share, months, before
        )
    return found


def with_ranges(predictions: pd.DataFrame, share: float, months: int) -> pd.DataFrame:
    """The test period's sales, each with the range known just before its month.

    Args:
        predictions: `backtest_periods()` output, with `location_level`. The first test
            months' ranges come from the validation months just before them.
        share: As in `price_range()`.
        months: As in `price_range()`.

    Returns:
        The test sales, plus `kind` and their range as multiples (`low`, `high`).
    """
    test = predictions[predictions["period"] == "test"].copy()
    test["kind"] = kind(test["location_level"])
    for month in test["month"].unique():
        for name, (low, high) in ranges(predictions, share, months, month).items():
            rows = (test["month"] == month) & (test["kind"] == name)
            test.loc[rows, ["low", "high"]] = low, high
    return test


def inside(sales: pd.DataFrame) -> pd.Series:
    """Whether each resale price fell inside its range (`low`, `high`)."""
    return (sales["resale_price"] / sales["estimate"]).between(
        sales["low"], sales["high"]
    )


def coverage(predictions: pd.DataFrame, share: float, months: int) -> pd.Series:
    """The share of resale prices inside their range, for each month of the test period.

    Args:
        predictions: As in `with_ranges()`.
        share: As in `price_range()`.
        months: As in `price_range()`.

    Returns:
        One share per test month, in order (0.79 = 79% of prices inside the range).
    """
    sales = with_ranges(predictions, share, months)
    return inside(sales).groupby(sales["month"]).mean().rename("coverage")


def shipped_range(shipped: dict, location_level: str) -> PriceRange:
    """The range a shipped price_range.json gives an estimate at this location level.

    Releases made before street-or-town ranges have a single range, for every estimate.
    """
    if location_level != "block" and "street_or_town" in shipped:
        shipped = shipped["street_or_town"]
    return PriceRange(shipped["low"], shipped["high"])


def summarise(predictions: pd.DataFrame, share: float, months: int) -> dict:
    """The ranges to ship, for the month after the latest estimates, and their coverage.

    Returns:
        The settings; the block range (`low`, `high`, as multiples of the estimate);
        the latest month of errors it comes from; the test coverage of both ranges
        together, on average over the test months and month by month; then
        `street_or_town`: that range and its own test coverage.
    """
    latest = predictions["month"].max()
    current = ranges(predictions, share, months, before=latest + 1)
    sales = with_ranges(predictions, share, months)
    hits = inside(sales)
    by_month = hits.groupby(sales["month"]).mean()
    coarse = sales["kind"] == "street_or_town"
    coarse_by_month = hits[coarse].groupby(sales.loc[coarse, "month"]).mean()
    return {
        "share": share,
        "months": months,
        "latest_month": str(latest),
        "low": round(float(current["block"].low), 6),
        "high": round(float(current["block"].high), 6),
        "test_coverage": round(float(by_month.mean()), 6),
        "test_coverage_by_month": {
            str(month): round(float(value), 6) for month, value in by_month.items()
        },
        "street_or_town": {
            "low": round(float(current["street_or_town"].low), 6),
            "high": round(float(current["street_or_town"].high), 6),
            "test_coverage": round(float(coarse_by_month.mean()), 6),
        },
    }
