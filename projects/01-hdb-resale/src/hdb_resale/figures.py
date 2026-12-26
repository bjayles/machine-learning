"""The two monitoring figures, drawn from monitoring/record.csv and the backtest.

Grey: the current backtest, a model retrained every month. Blue: the deployed model,
on the months after its training data. Static PNGs for the README.
"""

from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.dates import DateFormatter, MonthLocator
from matplotlib.ticker import PercentFormatter

from hdb_resale.monitoring import COVERAGE, LEVELS, MAX_LOG_MAE

LIVE = "#257de0"  # the reference palette's first slot
BACKTEST = "#a3a3a3"
TEXT = "#191919"
MUTED = "#666666"
GRID = "#e6e6e6"
BAND = "#f0f0f0"

plt.rcParams.update(
    {
        "font.size": 10,
        "text.color": TEXT,
        "axes.labelcolor": MUTED,
        "axes.edgecolor": GRID,
        "axes.grid": True,
        "axes.axisbelow": True,
        "grid.color": GRID,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "legend.frameon": False,
        "savefig.dpi": 150,
        "savefig.facecolor": "white",
    }
)


def draw(
    record: pd.DataFrame, backtest: pd.DataFrame, error_path: Path, coverage_path: Path
) -> None:
    """Draw both figures.

    Args:
        record: monitoring/record.csv: one row per live month.
        backtest: `scores()` of the backtest's test months, indexed by month (str).
        error_path: Where the error figure goes.
        coverage_path: Where the coverage figure goes.
    """
    live = record.set_index(_dates(record["month"]))
    past = backtest.set_index(_dates(backtest.index))
    _error(live, past, record["model_data_to"], error_path)
    _coverage(live, past, coverage_path)


def _error(live, past, model_data_to, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.plot(
        past.index,
        past["log_mae"],
        color=BACKTEST,
        lw=2,
        marker="o",
        ms=4,
        label="Backtest: retrained every month",
    )
    ax.plot(
        live.index,
        live["log_mae"],
        color=LIVE,
        lw=2,
        marker="o",
        ms=6,
        label="Live: the deployed model",
    )
    ax.axhline(MAX_LOG_MAE, color=MUTED, lw=1, ls="--")
    ax.annotate(
        "Good-enough limit (ADR-0006)",
        (1, MAX_LOG_MAE),
        xycoords=("axes fraction", "data"),
        xytext=(0, 4),
        textcoords="offset points",
        ha="right",
        color=MUTED,
        fontsize=9,
    )
    # Where a newly deployed model takes over
    for month, group in live.groupby(model_data_to.values, sort=False):
        start = group.index.min()
        ax.axvline(start, color=LIVE, lw=0.8, alpha=0.5)
        label = pd.Period(month, freq="M").strftime("%b %Y")
        ax.annotate(
            f"model trained to {label}",
            (start, 0),
            xycoords=("data", "axes fraction"),
            xytext=(3, 4),
            textcoords="offset points",
            color=LIVE,
            fontsize=8,
        )
    ax.set_ylim(
        0,
        max(
            MAX_LOG_MAE * 1.3, live["log_mae"].max() * 1.1, past["log_mae"].max() * 1.1
        ),
    )
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_ylabel("Average error (log-space MAE)")
    ax.legend(loc="upper left")
    fig.suptitle("How far off are the estimates?", x=0.06, ha="left", fontweight="bold")
    ax.set_title(
        "Per month of sales; about the average % gap between estimate and price",
        loc="left",
        color=MUTED,
        fontsize=9,
    )
    _month_axis(ax)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _coverage(live, past, path: Path) -> None:
    fig, axes = plt.subplots(2, 2, figsize=(8, 6), sharex=True)
    panels = [("All sales", "coverage", None)] + [
        (f"{level.capitalize()} level", f"coverage_{level}", f"sales_{level}")
        for level in LEVELS
    ]
    # Each month once: the live months the backtest doesn't cover yet, then the backtest
    months = pd.concat([past, live[~live.index.isin(past.index)]])
    for ax, (title, column, count) in zip(axes.flat, panels, strict=True):
        ax.axhspan(*COVERAGE, color=BAND, lw=0)
        ax.axhline(0.8, color=MUTED, lw=1, ls=":")
        ax.plot(
            past.index,
            past[column],
            color=BACKTEST,
            lw=2,
            marker="o",
            ms=4,
            label="Backtest: retrained every month",
        )
        ax.plot(
            live.index,
            live[column],
            color=LIVE,
            lw=2,
            marker="o",
            ms=6,
            label="Live: the deployed model",
        )
        if count:
            sales = months[count].sum()
            title = f"{title} · {sales:,} sales, {sales / months['sales'].sum():.1%}"
        ax.set_title(title, loc="left", fontsize=10)
        # Fallback levels have few sales a month, so they swing more
        ax.set_ylim(
            *((0.6, 1.0) if column in ("coverage", "coverage_block") else (0, 1))
        )
        ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        _month_axis(ax)
    axes[0, 0].legend(loc="lower left", fontsize=8)
    fig.suptitle(
        "Do real prices fall in the price range?", x=0.06, ha="left", fontweight="bold"
    )
    fig.text(
        0.06,
        0.885,
        "Share of resale prices inside the range, per month: it aims at 80%, the band"
        " is 75-85%.\nLocation level: the finest place the estimate knew (block, else"
        " street, else town). Scales differ by row.",
        color=MUTED,
        fontsize=8.5,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.87))
    fig.savefig(path)
    plt.close(fig)


def _dates(months) -> pd.DatetimeIndex:
    return pd.PeriodIndex(list(months), freq="M").to_timestamp()


def _month_axis(ax) -> None:
    ax.xaxis.set_major_locator(MonthLocator(bymonth=(1, 4, 7, 10)))
    ax.xaxis.set_major_formatter(DateFormatter("%b\n%Y"))
