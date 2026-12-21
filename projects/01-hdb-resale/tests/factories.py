"""Test data builders shared by the test files: small, valid tables to start from."""

import json
from datetime import date
from pathlib import Path

import pandas as pd
import yaml

from hdb_resale.clean import clean

# One valid raw resale transaction, as read from the snapshot (every value is text or
# a plain number, like `pd.read_csv` returns them)
VALID_ROW = {
    "month": "2017-01",
    "town": "ANG MO KIO",
    "flat_type": "2 ROOM",
    "block": "406",
    "street_name": "ANG MO KIO AVE 10",
    "storey_range": "10 TO 12",
    "floor_area_sqm": 44.0,
    "flat_model": "Improved",
    "lease_commence_date": 1979,
    "remaining_lease": "61 years 04 months",
    "resale_price": 232000.0,
}


def make_raw(*rows: dict) -> pd.DataFrame:
    """Raw table with one row per dict: each dict overrides some columns of VALID_ROW."""
    return pd.DataFrame([{**VALID_ROW, **row} for row in rows or [{}]])


def make_clean(months: list[str], rows_per_month: int = 2) -> pd.DataFrame:
    """Cleaned table with `rows_per_month` valid transactions in each registration month."""
    return clean(
        make_raw(*[{"month": m} for m in months for _ in range(rows_per_month)])
    )


# Ten months: 3 to train on, 2 windows for each period, the last month incomplete
TINY_MONTHS = [f"2017-{m:02d}" for m in range(1, 11)]

# Settings shaped like params.yaml, scaled down to the tiny snapshot
TINY_PARAMS = {
    "model": {"location": "block", "lease": "bands", "train_months": 3},
    "baseline": {"recent_months": 3},
    "price_range": {"share": 0.8, "months": 1},
    "backtest": {"n_windows": 2},
}


def write_tiny_project(folder: Path) -> None:
    """What the pipeline starts from, scaled down: a snapshot and params.yaml."""
    (folder / "data/raw").mkdir(parents=True)
    sales = [
        {
            "month": month,
            "town": town,
            "street_name": f"{town} ST 1",
            "floor_area_sqm": sqm,
            "resale_price": price,
        }
        for month in TINY_MONTHS
        for town, sqm, price in [
            ("ANG MO KIO", 44.0, 230_000.0),
            ("ANG MO KIO", 67.0, 330_000.0),
            ("BEDOK", 44.0, 250_000.0),
            ("BEDOK", 67.0, 360_000.0),
        ]
    ]
    make_raw(*sales).to_csv(folder / "data/raw/resale.csv", index=False)
    (folder / "data/raw/snapshot.json").write_text(
        json.dumps({"accessed_at": "2017-10-05T02:51:21+00:00"})
    )
    (folder / "params.yaml").write_text(yaml.safe_dump(TINY_PARAMS))


def renew_lease(folder: Path) -> None:
    """Make the tiny project's Bedok block answerable today.

    The sales' leases had 61 years left: set a start year that leaves as many now.
    """
    path = folder / "models/places.json"
    places = json.loads(path.read_text())
    places["BEDOK ST 1"]["blocks"]["406"] = date.today().year - 37
    path.write_text(json.dumps(places))
