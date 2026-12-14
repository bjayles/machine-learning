"""Stage `clean`: the raw snapshot, cleaned into a typed table."""

from pathlib import Path

import pandas as pd

from hdb_resale.clean import clean


def run(raw: Path, out: Path) -> None:
    """Clean the raw snapshot and save it as Parquet."""
    # Parquet keeps the types clean() sets (monthly periods, text blocks)
    cleaned = clean(pd.read_csv(raw, dtype={"block": str}))
    out.parent.mkdir(parents=True, exist_ok=True)
    cleaned.to_parquet(out, index=False)
    print(f"Saved {len(cleaned):,} cleaned rows to {out}")
