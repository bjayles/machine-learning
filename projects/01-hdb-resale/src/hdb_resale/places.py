"""Places: every street and block with a past sale, and what they determine (ADR-0010).

A street lies in one town and a block has one lease start year, so the API looks both
up instead of asking the buyer, who could enter a town the street isn't in without the
model noticing.
"""

import pandas as pd


def build_places(data: pd.DataFrame) -> dict[str, dict]:
    """List the streets, with their town and their blocks' lease start years.

    Args:
        data: The cleaned table.

    Returns:
        By street name: `town`, and `blocks`, the lease start year by block number.
        The rare sale recorded with another year than its block's is outvoted: the
        most frequent year wins.

    Raises:
        ValueError: If a street lies in several towns, which the lookup relies on
            never happening.
    """
    towns = data.groupby("street_name")["town"].unique()
    split = towns[towns.str.len() > 1]
    if not split.empty:
        raise ValueError(f"Streets in several towns: {', '.join(split.index)}")

    lease_starts = data.groupby(["street_name", "block"])["lease_commence_date"].agg(
        lambda years: int(years.mode().iloc[0])
    )
    return {
        street: {"town": towns[street][0], "blocks": blocks.droplevel(0).to_dict()}
        for street, blocks in lease_starts.groupby(level="street_name")
    }
