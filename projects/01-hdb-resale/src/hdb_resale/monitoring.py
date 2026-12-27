"""Monitoring: how the deployed model does on the sales that came after it (step 7).

The monthly refresh calls `run()` after retraining. The model main had until then is
the one deployed (each new model is released automatically, ADR-0011), so it is scored
on the months it had never seen. A live month is scored once, by the model that was
live, and both files below only grow:

    monitoring/record.csv    one row per month: error, bias, where prices fall against
                             the range, the market's move, HDB's revisions
    monitoring/segments.csv  the same month by location level, flat type and town:
                             drift often starts in one group

HDB's revisions are the rows it added to or removed from months the previous snapshot
already had (a changed row counts as one of each). Two figures are redrawn each month,
with the current backtest in grey for comparison. The normal-month check (ADR-0013)
looks at one month to decide a merge; this looks at the trend, where a slow drift shows.
"""

import json
import pickle
import subprocess
from pathlib import Path

import pandas as pd

from hdb_resale.evaluate import score
from hdb_resale.price_range import price_range
from hdb_resale.stages.common import (
    CLEANED,
    MODEL,
    MODEL_PREDICTIONS,
    PRICE_RANGE,
    RAW,
    SNAPSHOT_INFO,
    load_params,
)

RECORD = Path("monitoring/record.csv")
SEGMENTS = Path("monitoring/segments.csv")
ERROR_FIGURE = Path("monitoring/error.png")
COVERAGE_FIGURE = Path("monitoring/coverage.png")
MAX_LOG_MAE = 0.05  # the good-enough bar (ADR-0006)
COVERAGE = (0.75, 0.85)  # the band the normal-month check accepts (ADR-0013)
# The groups segments.csv breaks each month into: drift often starts in one of them
GROUPS = ("location_level", "flat_type", "town")


def scores(sales: pd.DataFrame) -> pd.DataFrame:
    """Score each month: error size, bias, and where prices fall against the range.

    Args:
        sales: One row per sale: `month`, `resale_price`, `estimate`, and the range
            around its estimate as multiples of it (`low`, `high`).

    Returns:
        One row per month (indexed by month): `sales`, `log_mae`, `mdape`, `p90_ape`,
        `mae` (S$) and `bias` (> 0: estimates too low), as in `evaluate.score()`; then
        `coverage`, `below_range` and `above_range`, the shares of prices inside,
        below and above their range.
    """
    errors = score(sales)[["sales", "log_mae", "mdape", "p90_ape", "mae", "bias"]]
    ratio = sales["resale_price"] / sales["estimate"]
    where = pd.DataFrame(
        {
            "month": sales["month"],
            "coverage": ratio.between(sales["low"], sales["high"]),
            "below_range": ratio < sales["low"],
            "above_range": ratio > sales["high"],
        }
    )
    return errors.join(where.groupby("month").mean())


def segments(sales: pd.DataFrame) -> pd.DataFrame:
    """Score each month within each group of sales (location level, flat type, town).

    Args:
        sales: As in `scores()`, plus the `GROUPS` columns.

    Returns:
        One row per month, group and value: `month`, `group` ("flat_type"), `value`
        ("4 ROOM"), then `sales`, `log_mae`, `bias` and `coverage` as in `scores()`.
    """
    parts = [
        scores(part)[["sales", "log_mae", "bias", "coverage"]]
        .reset_index()
        .assign(group=group, value=value)
        for group in GROUPS
        for value, part in sales.groupby(group)
    ]
    table = pd.concat(parts, ignore_index=True)
    columns = ["month", "group", "value", "sales", "log_mae", "bias", "coverage"]
    return table[columns].sort_values(["month", "group", "value"], ignore_index=True)


def market_move(cleaned: pd.DataFrame) -> pd.Series:
    """Each month's median price per m², as a change from the month before (0.01 = +1%).

    The model carries the latest month's price level forward, so a market that moves
    shows up as bias: this says how much it moved.
    """
    per_sqm = cleaned["resale_price"] / cleaned["floor_area_sqm"]
    return per_sqm.groupby(cleaned["month"]).median().pct_change().rename("market_move")


def backtest_sales(
    predictions: pd.DataFrame, share: float, months: int
) -> pd.DataFrame:
    """The backtest's test months, each with the range known just before it.

    Args:
        predictions: `backtest_periods()` output, with `location_level`.
        share: As in params.yaml's `price_range`.
        months: As in params.yaml's `price_range`.
    """
    test = predictions[predictions["period"] == "test"].copy()
    for month in test["month"].unique():
        low, high = price_range(predictions, share, months, before=month)
        test.loc[test["month"] == month, ["low", "high"]] = low, high
    return test


def live_sales(model, low: float, high: float, cleaned: pd.DataFrame) -> pd.DataFrame:
    """The complete months after the model's training data, with its estimates.

    Args:
        model: The deployed model (`predict()`, `location_level()`, `latest_month_`).
        low: The lower end of the price range shipped with it, as a multiple.
        high: Its upper end.
        cleaned: The new snapshot, cleaned (as in data/interim/resale.parquet). Its
            latest month is still filling up and is left out.
    """
    complete = sorted(cleaned["month"].unique())[:-1]
    new = [month for month in complete if month > model.latest_month_]
    sales = cleaned[cleaned["month"].isin(new)]
    without_prices = sales.drop(columns="resale_price")
    return sales.assign(
        estimate=list(model.predict(without_prices)),
        location_level=list(model.location_level(without_prices)),
        low=low,
        high=high,
    )


def revisions(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """Rows HDB added to or removed from the months the old snapshot already had.

    The old snapshot's latest month was still filling up: its new rows are sales, not
    revisions, so it is left out. A changed row counts as one removed, one added.

    Args:
        old: The previous raw snapshot (as in data/raw/resale.csv).
        new: The new raw snapshot.

    Returns:
        One row per month with a change: `month`, `added`, `removed`.
    """
    past = sorted(old["month"].unique())[:-1]
    old, new = (frame[frame["month"].isin(past)].astype(str) for frame in (old, new))
    difference = new.value_counts().sub(old.value_counts(), fill_value=0)
    changes = (
        pd.DataFrame(
            {"added": difference.clip(lower=0), "removed": (-difference).clip(lower=0)}
        )
        .groupby(level="month")
        .sum()
    )
    changes = changes[(changes["added"] > 0) | (changes["removed"] > 0)]
    return changes.astype(int).reset_index()


def update(record: pd.DataFrame, live: pd.DataFrame) -> pd.DataFrame:
    """Add the live months the record doesn't have yet; never rescore a month."""
    if record.empty:
        return live.reset_index(drop=True)
    new = live[~live["month"].isin(record["month"])]
    return pd.concat([record, new], ignore_index=True)


def live_release(tags: list[str], latest_month: str) -> str:
    """The release made from a model that learned up to `latest_month`, if any.

    Several can share a month (code changes): the latest one is the one that was live.
    Empty if none was made, e.g. when its release failed.
    """
    month = f"hdb-resale_{latest_month[2:4]}.{latest_month[5:7]}."
    numbers = [int(tag.removeprefix(month)) for tag in tags if tag.startswith(month)]
    return f"{month}{max(numbers)}" if numbers else ""


def summary(live: pd.DataFrame, changes: pd.DataFrame) -> str:
    """Markdown for the monthly PR: the live months scored, then HDB's revisions."""
    lines = ["| Month | Sales | Average gap | Bias | In range | Market move |"]
    lines.append("|---|---|---|---|---|---|")
    for row in live.itertuples():
        lines.append(
            f"| {row.month} | {row.sales:,} | {row.log_mae:.1%} | {row.bias:+.1%}"
            f" | {row.coverage:.1%} | {row.market_move:+.1%} |"
        )
    if live.empty:
        lines = ["No new complete month to score."]
    if changes.empty:
        lines.append("\nRevisions: none, past months are unchanged.")
    else:
        lines.append(
            "\nRevisions to past months:\n\n| Month | Rows added | Rows removed |"
        )
        lines.append("|---|---|---|")
        lines += [
            f"| {r.month} | {r.added} | {r.removed} |" for r in changes.itertuples()
        ]
    return "\n".join(lines)


def run(base: str, params_path: Path = Path("params.yaml")) -> None:
    """Score the model `base` had on the new months, update the record and figures.

    Run after `dvc repro`, on the new snapshot; prints the summary for the PR.
    """
    prefix = _git("rev-parse", "--show-prefix").strip()
    with _dvc_open(prefix + str(MODEL), base) as f:
        # Our own model, from our own storage: unpickling runs code
        model = pickle.load(f)
    shipped = json.loads(_git("show", f"{base}:./{PRICE_RANGE}"))
    cleaned = pd.read_parquet(CLEANED)
    sales = live_sales(model, shipped["low"], shipped["high"], cleaned)
    live = scores(sales).join(market_move(cleaned))
    live = live.reset_index().assign(
        model_data_to=str(model.latest_month_),
        release=live_release(
            _git("tag", "--list", "hdb-resale_*").split(), str(model.latest_month_)
        ),
    )
    live["month"] = live["month"].astype(str)
    by_group = segments(sales).assign(month=lambda d: d["month"].astype(str))

    with _dvc_open(prefix + str(RAW), base, mode="r") as f:
        changes = revisions(pd.read_csv(f), pd.read_csv(RAW))
    accessed = json.loads(SNAPSHOT_INFO.read_text())["accessed_at"][:10]
    live = live.assign(
        data_accessed=accessed,
        past_rows_added=int(changes["added"].sum()),
        past_rows_removed=int(changes["removed"].sum()),
    )

    RECORD.parent.mkdir(exist_ok=True)
    record = _append(RECORD, live)
    _append(SEGMENTS, by_group)

    settings = load_params(params_path)["price_range"]
    backtest = scores(
        backtest_sales(
            pd.read_parquet(MODEL_PREDICTIONS), settings["share"], settings["months"]
        )
    ).join(market_move(cleaned))
    backtest.index = backtest.index.astype(str)
    from hdb_resale.figures import draw  # matplotlib: only this command needs it

    draw(record, backtest, ERROR_FIGURE, COVERAGE_FIGURE)
    print(summary(live, changes))


def _append(path: Path, rows: pd.DataFrame) -> pd.DataFrame:
    """Add the months `path` doesn't have yet, save it and return it."""
    table = pd.read_csv(path, dtype={"month": str}) if path.exists() else rows[:0]
    table = update(table, rows)
    table.to_csv(path, index=False, float_format="%.6f")
    return table


def _dvc_open(path: str, rev: str, mode: str = "rb"):
    """A DVC-tracked file as it was at `rev`, from the cache or the DVC storage."""
    import dvc.api  # a development dependency: the monthly job and local runs have it

    return dvc.api.open(path, rev=rev, mode=mode)


def _git(*args: str) -> str:
    """Run git, fail loudly if it fails, and return what it prints."""
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True
    ).stdout
