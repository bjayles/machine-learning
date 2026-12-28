"""Estimator: from what a listing says to an estimate, a price range and a verdict.

The API's work, without the web: it translates the buyer's inputs into the model's (the
floor into a storey range, the block into its town and remaining lease), runs the model,
and applies the price range. Error messages never repeat an input: what buyers enter
must not end up in a log (ADR-0010).
"""

import json
import pickle
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Annotated, Literal, get_args

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from hdb_resale.models import HedonicRegression
from hdb_resale.price_range import shipped_range
from hdb_resale.schemas import FLAT_MODEL_GROUPS
from hdb_resale.stages.common import MODEL, PLACES, PRICE_RANGE, SNAPSHOT_INFO

# HDB leases run for 99 years
LEASE_YEARS = 99

# Amounts are rounded to the nearest S$1,000: more digits would suggest a precision the
# price range denies
ROUND_TO = 1_000

# Names as the source data writes them: upper case, no surrounding spaces
Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_upper=True, min_length=1, max_length=60
    ),
]


FlatType = Literal[
    "1 ROOM",
    "2 ROOM",
    "3 ROOM",
    "4 ROOM",
    "5 ROOM",
    "EXECUTIVE",
    "MULTI-GENERATION",
]


class Flat(BaseModel):
    """What the buyer enters, as the listing says it."""

    model_config = ConfigDict(
        extra="forbid",
        # The request the docs page pre-fills: without it, the page also fills in the
        # two optional place fields with dummy values, which are then refused
        json_schema_extra={
            "example": {
                "block": "406",
                "street": "Ang Mo Kio Ave 10",
                "flat_type": "2 ROOM",
                "flat_model": "Improved",
                "floor": 2,
                "floor_area_sqm": 44,
                "asking_price": 330_000,
            }
        },
    )

    block: Name
    street: Name = Field(description="Abbreviated as in HDB's data.")
    flat_type: FlatType
    flat_model: Literal[*FLAT_MODEL_GROUPS]
    floor: int = Field(ge=1, le=60)
    # The sales since 2017 run from 31 to 367 sqm
    floor_area_sqm: float = Field(ge=30, le=370)
    asking_price: float | None = Field(
        default=None,
        gt=0,
        le=100_000_000,
        description="In S$. Without it, there is no verdict.",
    )
    town: Name | None = Field(
        default=None, description="Only for a street with no past sale."
    )
    lease_start_year: int | None = Field(
        default=None, ge=1960, description="Only for a block with no past sale."
    )


class RangeInDollars(BaseModel):
    """The price range around the estimate."""

    low: int
    high: int
    share: float = Field(
        description="Share of resale prices the range is meant to contain."
    )


class ModelInfo(BaseModel):
    """Which model answered, and the data it learned from."""

    trained_up_to: str = Field(description="Latest registration month learned from.")
    data_as_of: date = Field(description="When the source data was downloaded.")


class Estimate(BaseModel):
    """What the buyer gets back, in S$."""

    estimate: int
    price_range: RangeInDollars
    verdict: Literal["fair", "high", "low"] | None = Field(
        description="Where the asking price sits: in, above or below the price range."
    )
    location_level: Literal["block", "street", "town"] = Field(
        description="The finest location with recent sales: the coarser, the less"
        " precise the estimate. Street and town estimates get a wider range."
    )
    model: ModelInfo


class FormOptions(BaseModel):
    """What a form needs to offer valid choices and to describe the model."""

    places: dict[str, list[str]] = Field(description="Each known street's blocks.")
    town: list[str]
    flat_type: list[str]
    flat_model: list[str]
    share: float = Field(
        description="Share of resale prices the range is meant to contain."
    )
    test_coverage: float = Field(
        description="Share that really landed inside, on the test period."
    )
    model: ModelInfo


class CannotEstimateError(Exception):
    """A well-formed request the estimator can't answer, and the field to change."""

    def __init__(self, field: str, message: str):
        """Name the field at fault and say what to do, without quoting its value."""
        super().__init__(message)
        self.field = field
        self.message = message


class Estimator:
    """The model, its price range and its places, ready to answer."""

    def __init__(
        self,
        model: HedonicRegression,
        price_range: dict,
        places: dict[str, dict],
        data_as_of: date,
        today: Callable[[], date] = date.today,
    ):
        """Assemble the parts the pipeline produced.

        Args:
            model: The fitted model (models/model.pkl).
            price_range: As in metrics/price_range.json.
            places: As in models/places.json.
            data_as_of: When the data snapshot was downloaded.
            today: The current date, which sets the remaining lease.

        Raises:
            ValueError: If the model and the price range come from different months.
        """
        trained_up_to = str(model.latest_month_)
        if trained_up_to != price_range["latest_month"]:
            raise ValueError(
                f"The model is trained up to {trained_up_to}, but the price range"
                f" comes from errors up to {price_range['latest_month']}"
            )
        self._model = model
        self._range = price_range
        self._places = places
        self._info = ModelInfo(trained_up_to=trained_up_to, data_as_of=data_as_of)
        self._today = today

    @classmethod
    def load(cls, folder: Path = Path(".")) -> "Estimator":
        """Read the pipeline's outputs from the project folder.

        Unpickling runs code, so `folder` must only hold a model we built ourselves.
        """
        with open(folder / MODEL, "rb") as f:
            model = pickle.load(f)
        snapshot = json.loads((folder / SNAPSHOT_INFO).read_text())
        return cls(
            model,
            price_range=json.loads((folder / PRICE_RANGE).read_text()),
            places=json.loads((folder / PLACES).read_text()),
            data_as_of=date.fromisoformat(snapshot["accessed_at"][:10]),
        )

    def form_options(self) -> FormOptions:
        """The choices for a form, and the facts to show next to the estimates."""
        return FormOptions(
            places={name: list(s["blocks"]) for name, s in self._places.items()},
            town=sorted({street["town"] for street in self._places.values()}),
            flat_type=get_args(FlatType),
            flat_model=sorted(FLAT_MODEL_GROUPS),
            share=self._range["share"],
            test_coverage=self._range["test_coverage"],
            model=self._info,
        )

    def estimate(self, flat: Flat) -> Estimate:
        """Estimate a flat's resale price, with its price range and verdict.

        Raises:
            CannotEstimateError: If a field is missing for this place, contradicts past
                sales, or describes a flat unlike any the model learned from.
        """
        row = self._model_input(flat)
        unseen = self._model.unseen(row)
        if unseen:
            # The model's feature names, in the buyer's terms
            fields = {
                "flat_model_group": "flat_model",
                "storey_range": "floor",
                "lease_band": "lease_start_year",
            }
            raise CannotEstimateError(
                fields.get(unseen[0], unseen[0]),
                "No recent sale of a flat like this one to estimate from",
            )

        value = float(self._model.predict(row).iloc[0])
        level = self._model.location_level(row).iloc[0]
        # Estimates from a street or a town are less precise: they have their own range
        ends = shipped_range(self._range, level)
        low = _rounded(value * ends.low)
        high = _rounded(value * ends.high)
        return Estimate(
            estimate=_rounded(value),
            price_range=RangeInDollars(low=low, high=high, share=self._range["share"]),
            verdict=_verdict(flat.asking_price, low, high),
            location_level=level,
            model=self._info,
        )

    def _model_input(self, flat: Flat) -> pd.DataFrame:
        """The flat as one row of the cleaned table, without its resale price."""
        today = self._today()
        town, lease_start = self._look_up(flat)
        if lease_start > today.year:
            raise CannotEstimateError(
                "lease_start_year", "The lease hasn't started yet"
            )
        # The start month isn't known, so count from mid-year: at most 6 months off
        elapsed = today.year + (today.month - 1) / 12 - (lease_start + 0.5)
        # The data's storey ranges are 3 floors each: 1 to 3, 4 to 6, ...
        lowest = (flat.floor - 1) // 3 * 3 + 1
        return pd.DataFrame(
            {
                "month": [pd.Period(today, freq="M")],
                "town": [town],
                "street_name": [flat.street],
                "block": [flat.block],
                "flat_type": [flat.flat_type],
                "flat_model_group": [FLAT_MODEL_GROUPS[flat.flat_model]],
                "storey_range": [f"{lowest:02d} TO {lowest + 2:02d}"],
                "floor_area_sqm": [flat.floor_area_sqm],
                "remaining_lease_years": [min(LEASE_YEARS - elapsed, LEASE_YEARS)],
            }
        )

    def _look_up(self, flat: Flat) -> tuple[str, int]:
        """The flat's town and lease start year: looked up, or entered if unknown."""
        street = self._places.get(flat.street, {"town": None, "blocks": {}})
        town = _known_or_entered("town", street["town"], flat.town, "street")
        lease_start = _known_or_entered(
            "lease_start_year",
            street["blocks"].get(flat.block),
            flat.lease_start_year,
            "block",
        )
        return town, lease_start


def _known_or_entered[T](field: str, known: T | None, entered: T | None, of: str) -> T:
    """What past sales say, or else what the buyer entered; refuse if they disagree."""
    if known is None and entered is None:
        raise CannotEstimateError(
            field,
            f"No past sale on this {of}: check its spelling, or enter the"
            f" {field.replace('_', ' ')}",
        )
    if known is not None and entered is not None and known != entered:
        raise CannotEstimateError(
            field, f"Doesn't match past sales on this {of}: correct it or leave it out"
        )
    return known if known is not None else entered


def _rounded(amount: float) -> int:
    return round(amount / ROUND_TO) * ROUND_TO


def _verdict(asking_price: float | None, low: int, high: int) -> str | None:
    """Where the asking price sits, against the range as shown to the buyer."""
    if asking_price is None:
        return None
    if asking_price > high:
        return "high"
    return "low" if asking_price < low else "fair"
