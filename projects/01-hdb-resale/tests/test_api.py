"""Tests for the estimator and its API: real requests, on a tiny hand-made market.

Every flat sold so far is worth S$500k in town A and S$250k in town B, whatever its
size, so the expected estimates can be read off directly.
"""

import logging
from datetime import date

import pytest
from fastapi.testclient import TestClient

from hdb_resale.api import create_app
from hdb_resale.clean import clean
from hdb_resale.estimator import Estimator, Flat
from hdb_resale.models import HedonicRegression
from hdb_resale.places import build_places

from factories import make_raw

PRICE_RANGE = {
    "share": 0.8,
    "latest_month": "2024-02",
    "low": 0.9,
    "high": 1.1,
    "test_coverage": 0.79,
    "street_or_town": {"low": 0.8, "high": 1.2, "test_coverage": 0.78},
}

# A flat on a known block, with nothing the API can look up
FLAT = {
    "block": "1",
    "street": "A ST",
    "flat_type": "3 ROOM",
    "flat_model": "Improved",
    "floor": 8,
    "floor_area_sqm": 60,
}


@pytest.fixture(scope="module")
def estimator():
    sales = [
        {
            "month": month,
            "town": town,
            "street_name": street,
            "block": block,
            "flat_type": "3 ROOM",
            "storey_range": "07 TO 09",
            "floor_area_sqm": sqm,
            # 70 years left in early 2024: the 70-75 band
            "lease_commence_date": 1995,
            "remaining_lease": "70 years 06 months",
            "resale_price": price,
        }
        for month in ["2024-01", "2024-02"]
        for town, street, block, price in [
            ("TOWN A", "A ST", "1", 500_000.0),
            ("TOWN A", "A ST", "2", 500_000.0),
            ("TOWN B", "B ST", "1", 250_000.0),
        ]
        for sqm in [50.0, 70.0]
    ]
    data = clean(make_raw(*sales))
    return Estimator(
        HedonicRegression(location="block").fit(data),
        price_range=PRICE_RANGE,
        places=build_places(data),
        data_as_of=date(2024, 3, 5),
        today=lambda: date(2024, 3, 10),
    )


@pytest.fixture
def client(estimator):
    return TestClient(create_app(estimator))


def ask(client, **changes):
    return client.post("/estimate", json={**FLAT, **changes})


def errors(response) -> dict[str, str]:
    """The faulty fields of a refused request, and why."""
    assert response.status_code == 422
    return {e["field"]: e["message"] for e in response.json()["errors"]}


def test_estimate_answers_the_whole_contract(client):
    response = ask(client, asking_price=520_000)

    assert response.status_code == 200
    assert response.json() == {
        "estimate": 500_000,
        "price_range": {"low": 450_000, "high": 550_000, "share": 0.8},
        "verdict": "fair",
        "location_level": "block",
        "model": {"trained_up_to": "2024-02", "data_as_of": "2024-03-05"},
    }


@pytest.mark.parametrize(
    ("asking_price", "verdict"),
    [
        (449_999, "low"),
        (450_000, "fair"),  # the ends belong to the range
        (550_000, "fair"),
        (550_001, "high"),
        (None, None),  # no asking price, nothing to judge
    ],
)
def test_verdict_places_the_asking_price_against_the_range(
    client, asking_price, verdict
):
    assert ask(client, asking_price=asking_price).json()["verdict"] == verdict


def test_place_names_are_read_whatever_their_case(client):
    assert ask(client, street=" a st ").json()["location_level"] == "block"


def test_town_is_looked_up_from_the_street(client):
    # Nothing in the request says which town: B ST's prices show it was found
    assert ask(client, street="B ST").json()["estimate"] == 250_000


def test_a_new_block_needs_its_lease_and_falls_back_to_the_street(client):
    assert "lease_start_year" in errors(ask(client, block="99"))

    result = ask(client, block="99", lease_start_year=1995).json()
    assert (result["location_level"], result["estimate"]) == ("street", 500_000)
    # Less precise than a block's: the wider street-or-town range
    ends = result["price_range"]
    assert (ends["low"], ends["high"]) == (400_000, 600_000)


def test_a_new_street_needs_its_town_and_falls_back_to_it(client):
    assert "town" in errors(ask(client, street="NEW ST", lease_start_year=1995))

    result = ask(client, street="NEW ST", town="TOWN B", lease_start_year=1995).json()
    assert (result["location_level"], result["estimate"]) == ("town", 250_000)


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        # Contradicts what past sales say about the place
        ({"town": "TOWN B"}, "town"),
        ({"lease_start_year": 1980}, "lease_start_year"),
        # Never seen in training: the model would silently use its reference level
        ({"floor": 40}, "floor"),
        ({"flat_type": "5 ROOM"}, "flat_type"),
        ({"flat_model": "Terrace"}, "flat_model"),
        ({"block": "99", "lease_start_year": 2020}, "lease_start_year"),
        ({"block": "99", "lease_start_year": 2030}, "lease_start_year"),
        # Malformed
        ({"floor": "eighth"}, "floor"),
        ({"floor_area_sqm": 5}, "floor_area_sqm"),
        ({"asking_prize": 500_000}, "asking_prize"),
    ],
)
def test_refuses_what_it_cannot_estimate_and_names_the_field(client, changes, field):
    assert list(errors(ask(client, **changes))) == [field]


def test_form_options_offer_the_known_places_and_the_models_facts(client):
    options = client.get("/form-options").json()

    assert options["places"] == {"A ST": ["1", "2"], "B ST": ["1"]}
    assert options["town"] == ["TOWN A", "TOWN B"]
    assert "3 ROOM" in options["flat_type"]
    assert "Improved" in options["flat_model"]
    assert (options["share"], options["test_coverage"]) == (0.8, 0.79)
    assert options["model"]["data_as_of"] == "2024-03-05"


def test_the_demo_page_has_a_field_for_each_input_and_the_legal_notices(client):
    page = client.get("/")

    assert page.status_code == 200
    for field in Flat.model_fields:
        assert f'name="{field}"' in page.text
    text = " ".join(page.text.split())
    for notice in [
        "Not affiliated with or endorsed by",
        "are not valuations or financial advice",
        "Singapore Open Data Licence version 1.0",
        "The details you enter are not stored",
    ]:
        assert notice in text
    # Its other files are served too
    for file in ["style.css", "page.js", "icon.svg"]:
        assert file in page.text
        assert client.get(f"/{file}").status_code == 200


def test_the_docs_example_is_a_valid_request(client):
    schemas = client.get("/openapi.json").json()["components"]["schemas"]

    # It parses; what it's worth is the real model's business
    Flat(**schemas["Flat"]["example"])


def test_storey_range_holds_the_floor(estimator):
    ranges = {
        floor: estimator._model_input(Flat(**{**FLAT, "floor": floor}))
        .loc[0, "storey_range"]
        .split(" TO ")
        for floor in (1, 3, 4, 9, 10)
    }

    assert ranges == {
        1: ["01", "03"],
        3: ["01", "03"],
        4: ["04", "06"],
        9: ["07", "09"],
        10: ["10", "12"],
    }


def test_refuses_a_price_range_from_another_month_than_the_model(estimator):
    with pytest.raises(ValueError, match=r"2024-02.*2024-01"):
        Estimator(
            estimator._model,
            price_range={**PRICE_RANGE, "latest_month": "2024-01"},
            places={},
            data_as_of=date(2024, 3, 5),
        )


# Values no log line or error would hold by chance
SECRETS = {"block": "777X", "street": "SECRET ST", "asking_price": 543_210}


def test_inputs_never_reach_the_logs_or_the_error_replies(client, caplog):
    caplog.set_level(logging.DEBUG)

    replies = [
        ask(client, asking_price=543_210),  # answered
        ask(client, **SECRETS),  # unknown place
        ask(client, **SECRETS, floor="SECRET FLOOR"),  # malformed
        client.get("/estimate/SECRET ST?block=777X"),  # typed into the URL
    ]

    assert [r.status_code for r in replies] == [200, 422, 422, 404]
    ours = [r.getMessage() for r in caplog.records if r.name == "hdb_resale.api"]
    assert len(ours) == 4
    assert "/estimate status=200" in ours[0]
    assert "location_level=block" in ours[0]
    for text in [*ours, *(r.text for r in replies)]:
        for secret in ["SECRET", "777X", "543210"]:
            assert secret not in text


def test_a_crash_is_logged_without_its_message(estimator, caplog, monkeypatch):
    def crash(flat):
        raise KeyError(flat.street)

    monkeypatch.setattr(estimator, "estimate", crash)

    response = ask(TestClient(create_app(estimator)), street="SECRET ST")

    assert response.status_code == 500
    assert "KeyError at " in caplog.text
    assert "SECRET" not in caplog.text + response.text
