"""The normal-month check: may a monthly refresh merge without a human? (ADR-0013).

The monthly job retrains on a new snapshot and opens a PR. The quality gate still
decides whether the model is good enough; this check decides whether the month looks
like the previous ones. If it does, the PR merges by itself; if not, it waits for a
human. Only the newest test month is new information, so the rules look at it:

    data volume   its sales are within 50%-150% of the median of the 12 months before
    nothing lost  the snapshot has at least as many rows as main's
    error         its log-space MAE is at most 0.05 (ADR-0006), and at most 0.005 above
                  the month before (the largest jump in the first year was 0.0016)
    coverage      its price-range coverage is within 75%-85% (first year: 77.9%-80.6%)

Each threshold is a little wider than anything seen in the first year: a false alarm
costs one click, a missed problem puts a worse model live. A slow drift passes every
month: spotting trends is monitoring's job.
"""

import json
import statistics
import subprocess

import pandas as pd

from hdb_resale.gate import Check
from hdb_resale.stages.common import PRICE_RANGE, SNAPSHOT_INFO, WINDOWS

SALES_RATIO = (0.5, 1.5)  # newest month's sales / median of the 12 months before
MAX_LOG_MAE = 0.05  # the good-enough bar on the whole test period (ADR-0006)
MAX_LOG_MAE_JUMP = 0.005  # newest month's log-space MAE minus the month before's
COVERAGE = (0.75, 0.85)  # around the 80% the price range aims at (ADR-0009)


def checks(
    windows: pd.DataFrame,
    price_range: dict,
    snapshot: dict,
    previous_snapshot: dict,
) -> list[Check]:
    """Run each rule of the normal-month check on the newest test month.

    Args:
        windows: Scores per backtest window, as in metrics/windows.csv.
        price_range: The range and its coverage per test month, as in
            metrics/price_range.json.
        snapshot: This snapshot's record, as in data/raw/snapshot.json.
        previous_snapshot: main's data/raw/snapshot.json.

    Returns:
        One `Check` per rule, in the order of the module docstring.
    """
    # The model's backtest windows, oldest first: validation, then test
    months = windows[windows["estimator"] == "model"].sort_values("month")
    newest, before = months.iloc[-1], months.iloc[-2]
    month = newest["month"]

    median = statistics.median(months["sales"].iloc[-13:-1])
    low, high = (ratio * median for ratio in SALES_RATIO)
    rows, previous_rows = snapshot["rows"], previous_snapshot["rows"]
    # Plain floats: pandas' NumPy numbers would make each `passed` a NumPy boolean
    sales = int(newest["sales"])
    log_mae = float(newest["log_mae"])
    jump = log_mae - float(before["log_mae"])
    coverage = price_range["test_coverage_by_month"][month]

    return [
        Check(
            "data volume",
            low <= sales <= high,
            f"{month}: {sales:,} sales, expected {low:,.0f} to {high:,.0f}",
        ),
        Check(
            "nothing lost",
            rows >= previous_rows,
            f"snapshot rows {previous_rows:,} -> {rows:,}",
        ),
        Check(
            "error",
            log_mae <= MAX_LOG_MAE and jump <= MAX_LOG_MAE_JUMP,
            f"{month}: log-space MAE {log_mae:.4f} (at most {MAX_LOG_MAE}),"
            f" {jump:+.4f} vs {before['month']} (at most +{MAX_LOG_MAE_JUMP})",
        ),
        Check(
            "coverage",
            COVERAGE[0] <= coverage <= COVERAGE[1],
            f"{month}: {coverage:.1%} of prices in their range"
            f" (expected {COVERAGE[0]:.0%} to {COVERAGE[1]:.0%})",
        ),
    ]


def run(base: str) -> None:
    """Check the newest month against the base, print each rule, exit 1 if unusual.

    Args:
        base: The git revision holding the previous snapshot's record, e.g. origin/main.
    """
    previous = subprocess.run(
        ["git", "show", f"{base}:./{SNAPSHOT_INFO}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    results = checks(
        windows=pd.read_csv(WINDOWS),
        price_range=json.loads(PRICE_RANGE.read_text()),
        snapshot=json.loads(SNAPSHOT_INFO.read_text()),
        previous_snapshot=json.loads(previous),
    )
    for check in results:
        print(f"{'pass' if check.passed else 'FAIL'}  {check.name}: {check.detail}")

    normal = all(check.passed for check in results)
    print(f"Month: {'normal' if normal else 'unusual, needs a human'}")
    if not normal:
        raise SystemExit(1)
