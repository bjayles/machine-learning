"""Stage `price-range`: the range to ship with the model, and its coverage."""

import json
from pathlib import Path

import pandas as pd

from hdb_resale.price_range import summarise
from hdb_resale.stages.common import MODEL_PREDICTIONS, PRICE_RANGE, load_params


def run(params_path: Path) -> None:
    """Build the range with the settings in params.yaml and write it."""
    summary = summarise(
        pd.read_parquet(MODEL_PREDICTIONS), **load_params(params_path)["price_range"]
    )
    PRICE_RANGE.parent.mkdir(exist_ok=True)
    PRICE_RANGE.write_text(json.dumps(summary, indent=2) + "\n")
    print(
        f"{summary['share']:.0%} price range: {summary['low'] - 1:+.1%} to"
        f" {summary['high'] - 1:+.1%} of the estimate"
        f" (test coverage {summary['test_coverage']:.1%})"
    )
