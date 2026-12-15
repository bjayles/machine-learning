"""Paths and helpers the stages share."""

from pathlib import Path

import pandas as pd
import yaml

RAW = Path("data/raw/resale.csv")
SNAPSHOT = Path("data/raw/resale.csv.dvc")
SNAPSHOT_INFO = Path("data/raw/snapshot.json")
CLEANED = Path("data/interim/resale.parquet")
MODEL_PREDICTIONS = Path("data/predictions/model.parquet")
BASELINE_PREDICTIONS = Path("data/predictions/baseline.parquet")
SUMMARY = Path("metrics/summary.json")
WINDOWS = Path("metrics/windows.csv")
PRICE_RANGE = Path("metrics/price_range.json")
MODEL = Path("models/model.pkl")
PLACES = Path("models/places.json")
RECEIPT = Path("metrics/mlflow_run.json")


def load_params(path: Path) -> dict:
    """Read the settings file (params.yaml)."""
    return yaml.safe_load(path.read_text())


def model_settings(params: dict) -> tuple[dict, int]:
    """Split the model's settings into its own options and its training window."""
    model_params = dict(params["model"])
    train_months = model_params.pop("train_months")
    return model_params, train_months


def save_parquet(predictions: pd.DataFrame, path: Path) -> None:
    """Write a backtest's estimates, creating the folder if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    predictions.to_parquet(path, index=False)
    print(f"Saved {len(predictions):,} estimates to {path}")
