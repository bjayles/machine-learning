"""The two monitoring figures, drawn from monitoring/record.csv and the backtest.

Grey: the current backtest, a model retrained every month. Blue: the deployed model,
on the months after its training data. Static PNGs for the README; the details (by
location level, flat type...) are statistics in monitoring/, not figures.
"""

from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.dates import MonthLocator, num2date
from matplotlib.ticker import FuncFormatter, MultipleLocator, PercentFormatter

from hdb_resale.monitoring import COVERAGE, MAX_LOG_MAE

LIVE = "#257de0"  # the reference palette's first slot
BACKTEST = "#a3a3a3"
TEXT = "#191919"
MUTED = "#666666"
GRID = "#e6e6e6"
BAND = "#f0f0f0"
BACKTEST_LABEL = (
    "Backtest: each month estimated by a model trained on the 24 months before"
)
LIVE_LABEL = "Released model: the one actually published at the time"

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

    fig, ax, top = _figure(
        "How far are the estimates from the real prices?",
        "For each month's sales: the average gap between a flat's estimate and the price"
        " it actually sold for.\nLower is better. 4% means a S\\$500,000 flat was, on"
        " average, estimated about S\\$20,000 too high or too low.",
    )
    _lines(ax, past, live, "log_mae")
    ax.axhline(MAX_LOG_MAE, color=MUTED, lw=1, ls="--")
    _note(ax, MAX_LOG_MAE, "Above this, the model isn't good enough (ADR-0006)")
    _model_changes(ax, live, record["model_data_to"])
    highest = max(MAX_LOG_MAE * 1.3, live["log_mae"].max() * 1.1, past["log_mae"].max())
    ax.set_ylim(0, highest)
    ax.set_ylabel("Average gap")
    _save(fig, ax, error_path, top)

    fig, ax, top = _figure(
        "How often does the real price fall in the price range?",
        "Each estimate comes with a range meant to hold 8 in 10 real prices. It is set"
        " from the errors of the 3 months before,\nso it adjusts by itself: the line"
        " should stay near 80% (grey band: normal). It drops when errors grow faster\n"
        "than the range can follow (a sudden market move), or when the model isn't"
        " refreshed.",
    )
    ax.axhspan(*COVERAGE, color=BAND, lw=0)
    ax.axhline(0.8, color=MUTED, lw=1, ls=":")
    _lines(ax, past, live, "coverage")
    _model_changes(ax, live, record["model_data_to"])
    ax.set_ylim(0.7, 0.9)
    ax.yaxis.set_major_locator(MultipleLocator(0.05))
    ax.set_ylabel("Inside the range")
    _save(fig, ax, coverage_path, top)


def _figure(title: str, subtitle: str):
    """A figure with a title, an explanation, and one chart of months.

    Returns the figure, its chart, and where the chart's area must stop at the top.
    """
    subtitle += (
        "\nGrey is redone each month on the latest data; blue points are recorded once"
        " and never change."
    )
    lines = subtitle.count("\n") + 1
    # Heights in inches: the chart, then the title and one line per explanation line
    height = 3.6 + 0.55 + 0.2 * lines
    fig, ax = plt.subplots(figsize=(9, height))
    fig.suptitle(title, x=0.06, y=1 - 0.15 / height, ha="left", va="top",
                 fontweight="bold", fontsize=12)  # fmt: skip
    fig.text(0.06, 1 - 0.48 / height, subtitle, color=MUTED, fontsize=9,
             linespacing=1.5, va="top")  # fmt: skip
    top = 1 - (0.7 + 0.2 * lines) / height
    return fig, ax, top


def _lines(ax, past: pd.DataFrame, live: pd.DataFrame, column: str) -> None:
    for frame, color, size, label in [
        (past, BACKTEST, 4, BACKTEST_LABEL),
        (live, LIVE, 6, LIVE_LABEL),
    ]:
        ax.plot(frame.index, frame[column], color=color, lw=2, marker="o", ms=size,
                label=label)  # fmt: skip
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.legend(loc="lower left", fontsize=9)


def _note(ax, y: float, text: str) -> None:
    ax.annotate(text, (1, y), xycoords=("axes fraction", "data"), xytext=(0, 4),
                textcoords="offset points", ha="right", color=MUTED, fontsize=8.5)  # fmt: skip


def _model_changes(ax, live: pd.DataFrame, model_data_to: pd.Series) -> None:
    """A thin line where a newly deployed model takes over."""
    for month, group in live.groupby(model_data_to.values, sort=False):
        start = group.index.min()
        ax.axvline(start, color=LIVE, lw=0.8, alpha=0.5)
        label = pd.Period(month, freq="M").strftime("%b %Y")
        ax.annotate(f"model trained up to {label}", (start, 1),
                    xycoords=("data", "axes fraction"), xytext=(-3, -12),
                    textcoords="offset points", ha="right", color=LIVE, fontsize=8)  # fmt: skip


def _save(fig, ax, path: Path, top: float) -> None:
    # Every month, with its year under January and under the first month shown
    ax.xaxis.set_major_locator(MonthLocator())
    first = ax.get_xlim()[0]
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: _month_label(x, first)))
    ax.tick_params(axis="x", labelsize=8.5)
    fig.subplots_adjust(left=0.08, right=0.97, bottom=0.55 / fig.get_figheight(), top=top,
                        )  # fmt: skip
    fig.savefig(path)
    plt.close(fig)


def _month_label(x: float, first: float) -> str:
    month = num2date(x)
    with_year = month.month == 1 or x - first < 32
    return month.strftime("%b\n%Y" if with_year else "%b")


def _dates(months) -> pd.DatetimeIndex:
    return pd.PeriodIndex(list(months), freq="M").to_timestamp()
