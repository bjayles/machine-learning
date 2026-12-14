"""Stage `train`: the model to ship, fit on the latest complete months."""

import pickle
from pathlib import Path

import pandas as pd

from hdb_resale.models import HedonicRegression
from hdb_resale.stages.common import CLEANED, MODEL, load_params, model_settings
from hdb_resale.train import train


def run(params_path: Path) -> None:
    """Fit the model with the settings in params.yaml and pickle it."""
    model_params, train_months = model_settings(load_params(params_path))
    model = train(
        pd.read_parquet(CLEANED), HedonicRegression(**model_params), train_months
    )
    MODEL.parent.mkdir(exist_ok=True)
    with open(MODEL, "wb") as f:
        pickle.dump(model, f)
    print(f"Saved the model, trained up to {model.latest_month_}, to {MODEL}")
