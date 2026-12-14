"""Stage `backtest-model`: the model's estimates on both periods."""

from pathlib import Path

import pandas as pd

from hdb_resale.backtest import backtest_periods
from hdb_resale.models import HedonicRegression
from hdb_resale.stages.common import (
    CLEANED,
    MODEL_PREDICTIONS,
    load_params,
    model_settings,
    save_parquet,
)


def run(params_path: Path) -> None:
    """Backtest the model with the settings in params.yaml."""
    params = load_params(params_path)
    model_params, train_months = model_settings(params)
    predictions = backtest_periods(
        pd.read_parquet(CLEANED),
        HedonicRegression(**model_params),
        train_months=train_months,
        **params["backtest"],
    )
    save_parquet(predictions, MODEL_PREDICTIONS)
