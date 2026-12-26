"""Monitoring: how the deployed model does on the sales that came after it (step 7).

The monthly refresh calls `run()` after retraining. The model main had until then is
the one deployed (each new model is released automatically, ADR-0011), so it is scored
on the months it had never seen: its live error and its price range's coverage, by
location level too. The rows go to monitoring/record.csv, which only grows: a live
month is scored once, by the model that was live. The refresh also counts the rows HDB
added to or removed from months already in the previous snapshot (a changed row counts
as one of each).

Two figures are redrawn from the record each month, with the current backtest in grey
for comparison: the backtest is what a model retrained every month would have scored.
The normal-month check (ADR-0013) looks at one month to decide a merge; this looks at
the trend, which is where a slow drift shows.
"""

import json
import pickle
import subprocess
from pathlib import Path

import numpy as np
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

LEVELS = ("block", "street", "town")
RECORD = Path("monitoring/record.csv")
ERROR_FIGURE = Path("monitoring/error.png")
COVERAGE_FIGURE = Path("monitoring/coverage.png")
MAX_LOG_MAE = 0.05  # the good-enough bar (ADR-0006)
COVERAGE = (0.75, 0.85)  # the band the normal-month check accepts (ADR-0013)


def scores(sales: pd.DataFrame) -> pd.DataFrame:
    """Score each month: error size, and the share of prices inside their range.

    Args:
        sales: One row per sale: `month`, `resale_price`, `estimate`, `location_level`,
            and the range around its estimate as multiples of it (`low`, `high`).

    Returns:
        One row per month (indexed by month): `sales`, `log_mae`, `mdape`, `p90_ape`,
        `coverage`, then per location level the number of sales (`sales_block`...)
        and their coverage (`coverage_block`..., empty when it has no sale).
    """
    errors = score(sales)[["sales", "log_mae", "mdape", "p90_ape"]]
    ratio = sales["resale_price"] / sales["estimate"]
    sales = sales.assign(inside=ratio.between(sales["low"], sales["high"]))
    by_level = sales.pivot_table(
        index="month",
        columns="location_level",
        values="inside",
        aggfunc=["size", "mean"],
    )
    table = errors.assign(coverage=sales.groupby("month")["inside"].mean())
    for level in LEVELS:
        if ("size", level) in by_level:
            table[f"sales_{level}"] = by_level[("size", level)].fillna(0).astype(int)
            table[f"coverage_{level}"] = by_level[("mean", level)]
        else:
            table[f"sales_{level}"] = 0
            table[f"coverage_{level}"] = np.nan
    return table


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


def summary(live: pd.DataFrame, changes: pd.DataFrame) -> str:
    """Markdown for the monthly PR: the live months scored, then HDB's revisions."""
    lines = ["| Month | Sales | Average error | In range | Street / town level |"]
    lines.append("|---|---|---|---|---|")
    for row in live.itertuples():
        fallback = row.sales_street + row.sales_town
        lines.append(
            f"| {row.month} | {row.sales:,} | {row.log_mae:.1%} | {row.coverage:.1%}"
            f" | {fallback:,} sales |"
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
    live = scores(
        live_sales(model, shipped["low"], shipped["high"], pd.read_parquet(CLEANED))
    )
    live = live.reset_index().assign(model_data_to=str(model.latest_month_))
    live["month"] = live["month"].astype(str)

    with _dvc_open(prefix + str(RAW), base, mode="r") as f:
        changes = revisions(pd.read_csv(f), pd.read_csv(RAW))
    accessed = json.loads(SNAPSHOT_INFO.read_text())["accessed_at"][:10]
    live = live.assign(
        data_accessed=accessed,
        past_rows_added=int(changes["added"].sum()),
        past_rows_removed=int(changes["removed"].sum()),
    )

    record = pd.read_csv(RECORD, dtype={"month": str}) if RECORD.exists() else live[:0]
    record = update(record, live)
    RECORD.parent.mkdir(exist_ok=True)
    record.to_csv(RECORD, index=False, float_format="%.6f")

    settings = load_params(params_path)["price_range"]
    backtest = scores(
        backtest_sales(
            pd.read_parquet(MODEL_PREDICTIONS), settings["share"], settings["months"]
        )
    )
    backtest.index = backtest.index.astype(str)
    from hdb_resale.figures import draw  # matplotlib: only this command needs it

    draw(record, backtest, ERROR_FIGURE, COVERAGE_FIGURE)
    print(summary(live, changes))


def _dvc_open(path: str, rev: str, mode: str = "rb"):
    """A DVC-tracked file as it was at `rev`, from the cache or the DVC storage."""
    import dvc.api  # a development dependency: the monthly job and local runs have it

    return dvc.api.open(path, rev=rev, mode=mode)


def _git(*args: str) -> str:
    """Run git, fail loudly if it fails, and return what it prints."""
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True
    ).stdout
