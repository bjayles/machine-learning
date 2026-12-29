"""Tests for the hedonic regression: each one fits it on a tiny hand-made market.

Prices are built from known multiplicative effects (a town premium, a monthly rise, a
size elasticity, lease bands), so a correct model must recover them exactly; expected
estimates are worked out by hand in the comments.
"""

import pickle

import numpy as np
import pandas as pd
import pytest

from hdb_resale.clean import clean
from hdb_resale.models import HedonicRegression

from factories import make_raw


def sale(
    month="2024-01",
    town="ANG MO KIO",
    block="406",
    street="ANG MO KIO AVE 10",
    sqm=64.0,
    lease="70 years",
    price=1.0,
):
    return {
        "month": month,
        "town": town,
        "block": block,
        "street_name": street,
        "floor_area_sqm": float(sqm),
        "remaining_lease": lease,
        "resale_price": float(price),
    }


def table(*sales: dict) -> pd.DataFrame:
    return clean(make_raw(*sales))


def estimate(model: HedonicRegression, **flat) -> float:
    """The model's estimate for one flat, sent without its price (as backtest() does)."""
    test = table(sale(**flat)).drop(columns="resale_price")
    return model.predict(test).iloc[0]


def test_town_and_month_effects_multiply_and_the_latest_month_carries_forward():
    # Tampines is 25% above Ang Mo Kio; February is 10% above January, in both towns
    model = HedonicRegression().fit(
        table(
            sale(month="2024-01", price=400_000),
            sale(month="2024-02", price=440_000),
            sale(month="2024-01", town="TAMPINES", price=500_000),
            sale(month="2024-02", town="TAMPINES", price=550_000),
        )
    )

    # March was never seen: it gets February's level, the latest one
    assert estimate(model, month="2024-03") == pytest.approx(440_000)
    assert estimate(model, month="2024-03", town="TAMPINES") == pytest.approx(550_000)


def test_price_scales_with_floor_area_through_its_elasticity():
    # Price grows with the square root of floor area: 64 m² -> 400k, 100 m² -> 500k
    model = HedonicRegression().fit(
        table(sale(sqm=64, price=400_000), sale(sqm=100, price=500_000))
    )

    # 81 m²: 400k x sqrt(81 / 64) = 450k
    assert estimate(model, sqm=81) == pytest.approx(450_000)


def test_remaining_lease_acts_in_five_year_bands():
    # A step between the 60-65 and 85-90 year bands, nothing within a band
    model = HedonicRegression().fit(
        table(
            sale(lease="60 years", price=400_000),
            sale(lease="88 years", price=460_000),
        )
    )

    # Same band, same level: 62 years like 60, 86 years like 88
    assert estimate(model, lease="62 years") == pytest.approx(400_000)
    assert estimate(model, lease="86 years") == pytest.approx(460_000)


def test_month_levels_form_a_price_index():
    # The same flat is 10% dearer in February and 21% dearer in March than in January
    model = HedonicRegression().fit(
        table(
            sale(month="2024-01", price=400_000),
            sale(month="2024-02", price=440_000),
            sale(month="2024-03", price=484_000),
        )
    )

    index = model.price_index()

    # Relative to the first training month
    assert list(index.index) == [
        pd.Period(m, freq="M") for m in ["2024-01", "2024-02", "2024-03"]
    ]
    assert list(index) == pytest.approx([1.00, 1.10, 1.21])


def test_effects_are_multipliers_against_the_reference_value():
    model = HedonicRegression().fit(
        table(sale(price=400_000), sale(town="TAMPINES", price=500_000))
    )

    effects = model.effects("town")

    # Ang Mo Kio is the reference (first alphabetically); Tampines is 25% above it
    assert effects.to_dict() == pytest.approx({"ANG MO KIO": 1.0, "TAMPINES": 1.25})


def test_linear_lease_option_draws_one_straight_line_on_log_price():
    # Each extra year of lease adds the same percentage: 60 -> 400k, 70 -> 440k
    model = HedonicRegression(lease="linear").fit(
        table(
            sale(lease="60 years", price=400_000), sale(lease="70 years", price=440_000)
        )
    )

    # Halfway in years is halfway on the log scale: sqrt(400k x 440k)
    assert estimate(model, lease="65 years") == pytest.approx(
        (400_000 * 440_000) ** 0.5
    )


def street_market() -> pd.DataFrame:
    # Two Ang Mo Kio streets 10% apart, and one Tampines street
    return table(
        sale(street="AVE 1", price=400_000),
        sale(street="AVE 2", price=440_000),
        sale(town="TAMPINES", street="ST 1", price=500_000),
    )


def test_street_option_learns_each_streets_level():
    model = HedonicRegression(location="street").fit(street_market())

    # The town-level model would blend both streets: sqrt(400k x 440k), about 419.5k
    assert estimate(model, street="AVE 2") == pytest.approx(440_000)


def test_unseen_street_falls_back_to_the_town_level_model():
    train = street_market()
    model = HedonicRegression(location="street").fit(train)
    town_level = HedonicRegression().fit(train)

    # No sale on this street in training: use the model that only knows the town
    assert estimate(model, street="NEW STREET") == pytest.approx(
        estimate(town_level, street="NEW STREET")
    )
    assert estimate(model, street="NEW STREET") == pytest.approx(
        (400_000 * 440_000) ** 0.5
    )


def block_market() -> pd.DataFrame:
    # Two blocks of the same street 10% apart, a second street, and another town
    return table(
        sale(block="1", street="AVE 1", price=400_000),
        sale(block="2", street="AVE 1", price=440_000),
        sale(block="3", street="AVE 2", price=500_000),
        sale(block="4", town="TAMPINES", street="ST 1", price=600_000),
    )


def test_block_option_learns_each_blocks_level():
    model = HedonicRegression(location="block").fit(block_market())

    assert estimate(model, block="2", street="AVE 1") == pytest.approx(440_000)


def test_unseen_block_falls_back_to_the_street_level_model():
    train = block_market()
    model = HedonicRegression(location="block").fit(train)

    # A new block on AVE 1: the street-level model's estimate, between its two blocks
    new_block = {"block": "99", "street": "AVE 1"}
    street_level = HedonicRegression(location="street").fit(train)
    assert estimate(model, **new_block) == pytest.approx(
        estimate(street_level, **new_block)
    )
    assert estimate(model, **new_block) == pytest.approx((400_000 * 440_000) ** 0.5)


def test_unknown_location_level_fails_loudly():
    with pytest.raises(ValueError, match="location"):
        HedonicRegression(location="postcode")


def test_the_same_sales_give_the_same_file_whatever_the_rounding():
    # Reordering the sales changes only how the last decimals round, like another
    # machine would. 600 sales with noise: enough for the default solver to differ
    rng = np.random.default_rng(0)
    sales = table(
        *(
            sale(
                month=f"2024-{rng.integers(1, 13):02}",
                street=f"STREET {rng.integers(8)}",
                block=str(rng.integers(12)),
                sqm=rng.integers(40, 140),
                price=rng.integers(300_000, 900_000),
            )
            for _ in range(600)
        )
    )
    files = {
        pickle.dumps(HedonicRegression(location="block").fit(shuffled))
        for shuffled in (sales, *(sales.sample(frac=1, random_state=k) for k in (1, 2)))
    }

    assert len(files) == 1
