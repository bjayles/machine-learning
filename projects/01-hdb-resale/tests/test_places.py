"""Tests for the table of streets and blocks the API looks up (project ADR-0010)."""

import pytest

from hdb_resale.clean import clean
from hdb_resale.places import build_places

from factories import make_raw


def sale(street: str, block: str, town: str = "BEDOK", lease_start: int = 1980) -> dict:
    return {
        "street_name": street,
        "block": block,
        "town": town,
        "lease_commence_date": lease_start,
    }


def test_build_places_lists_each_streets_town_and_blocks():
    # Block 1 exists on both streets: they must stay apart
    sales = make_raw(
        sale("BEDOK NTH RD", "1", lease_start=1978),
        sale("BEDOK NTH RD", "2A", lease_start=2001),
        sale("YISHUN RING RD", "1", town="YISHUN", lease_start=1985),
    )

    assert build_places(clean(sales)) == {
        "BEDOK NTH RD": {"town": "BEDOK", "blocks": {"1": 1978, "2A": 2001}},
        "YISHUN RING RD": {"town": "YISHUN", "blocks": {"1": 1985}},
    }


def test_build_places_outvotes_a_stray_lease_year():
    sales = make_raw(
        *[sale("TEBAN GDNS RD", "37", lease_start=y) for y in (1966, 1981, 1966)]
    )

    assert build_places(clean(sales))["TEBAN GDNS RD"]["blocks"] == {"37": 1966}


def test_build_places_refuses_a_street_in_two_towns():
    sales = make_raw(sale("MAIN RD", "1"), sale("MAIN RD", "2", town="YISHUN"))

    with pytest.raises(ValueError, match="MAIN RD"):
        build_places(clean(sales))
