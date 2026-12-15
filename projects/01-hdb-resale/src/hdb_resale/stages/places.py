"""Stage `places`: the streets and blocks the API looks up, shipped with the model."""

import json

import pandas as pd

from hdb_resale.places import build_places
from hdb_resale.stages.common import CLEANED, PLACES


def run() -> None:
    """Build the table from the cleaned sales and write it."""
    places = build_places(pd.read_parquet(CLEANED))
    PLACES.parent.mkdir(exist_ok=True)
    PLACES.write_text(json.dumps(places, indent=1) + "\n")
    blocks = sum(len(street["blocks"]) for street in places.values())
    print(f"Saved {len(places):,} streets and {blocks:,} blocks to {PLACES}")
