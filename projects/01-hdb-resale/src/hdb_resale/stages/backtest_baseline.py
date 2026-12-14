"""Stage `backtest-baseline`: the reference baseline's estimates on both periods."""

from pathlib import Path

import pandas as pd

from hdb_resale.backtest import backtest_periods
from hdb_resale.baselines import TownFlatTypeMedian
from hdb_resale.stages.common import (
    BASELINE_PREDICTIONS,
    CLEANED,
    load_params,
    save_parquet,
)


def run(params_path: Path) -> None:
    """Backtest the baseline with the settings in params.yaml."""
    params = load_params(params_path)
    baseline = TownFlatTypeMedian(**params["baseline"])
    predictions = backtest_periods(
        pd.read_parquet(CLEANED), baseline, **params["backtest"]
    )
    save_parquet(predictions, BASELINE_PREDICTIONS)
