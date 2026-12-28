"""Stage `price-range`: the ranges to ship with the model, and their coverage."""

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
    coarse = summary["street_or_town"]
    print(
        f"{summary['share']:.0%} price range: {summary['low'] - 1:+.1%} to"
        f" {summary['high'] - 1:+.1%} of the estimate, {coarse['low'] - 1:+.1%} to"
        f" {coarse['high'] - 1:+.1%} from a street or town"
        f" (test coverage {summary['test_coverage']:.1%}, street or town"
        f" {coarse['test_coverage']:.1%})"
    )
