"""Stage `evaluate`: both backtests scored, and the good-enough check."""

import json

import pandas as pd

from hdb_resale.evaluate import evaluate
from hdb_resale.stages.common import (
    BASELINE_PREDICTIONS,
    MODEL_PREDICTIONS,
    SUMMARY,
    WINDOWS,
)


def run() -> None:
    """Score both backtests and write the metrics files."""
    windows, summary = evaluate(
        pd.read_parquet(MODEL_PREDICTIONS), pd.read_parquet(BASELINE_PREDICTIONS)
    )
    SUMMARY.parent.mkdir(exist_ok=True)
    windows.to_csv(WINDOWS, index=False)
    SUMMARY.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary["model"], indent=2))
    print(f"Good enough on the test period: {summary['good_enough']['all']}")
