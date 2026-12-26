"""Automatic releases: does this commit ship a new model, under which name, with which notes?

Every push to main runs `hdb-resale release` (.github/workflows/hdb-resale-release.yml).
A release is made when a merge changes what ships with the model, according to the
fingerprints in dvc.lock: the model, the table of places, the price range. Changes that
don't touch them (docs, tests) make no release (ADR-0011).

Its name is `hdb-resale_YY.MM.N`: YY.MM is the latest month the model learned from, N
counts the releases made from it. Its notes are written from the committed metrics.
"""

import json
import subprocess
from pathlib import Path

import pandas as pd
import yaml

from hdb_resale.stages.common import (
    MODEL,
    PLACES,
    PRICE_RANGE,
    SNAPSHOT_INFO,
    SUMMARY,
    WINDOWS,
    load_params,
)

PREFIX = "hdb-resale_"
TITLE = "Resale Flat Check"  # "HDB" may only describe the flats (Housing and Development Act)
DATASET = (
    "[Resale flat prices based on registration date from Jan-2017 onwards]"
    "(https://data.gov.sg/datasets/d_8b84c4ee58e3cfc0ece0d773c8ca6abc/view)"
)
LICENCE = (
    "[Singapore Open Data Licence version 1.0](https://data.gov.sg/open-data-licence)"
)
REPO = "https://github.com/bjayles/machine-learning"


def shipped(lock: dict) -> dict[str, str]:
    """The fingerprint of each file that ships with the model, from dvc.lock.

    Args:
        lock: dvc.lock, parsed.

    Returns:
        {path: md5} for the model, the table of places and the price range, those
        that dvc.lock lists (an older one may lack some).
    """
    wanted = {str(MODEL), str(PLACES), str(PRICE_RANGE)}
    found = {}
    for stage in lock["stages"].values():
        for out in stage.get("outs", []):
            if out["path"] in wanted:
                found[out["path"]] = out["md5"]
    return found


def name(latest_month: str, tags: list[str]) -> str:
    """The next release name for a model that learned up to `latest_month`.

    Args:
        latest_month: The latest month learned from, "YYYY-MM".
        tags: The existing tags.

    Returns:
        "hdb-resale_YY.MM.N", N being one more than the highest so far for that month.
    """
    month = f"{latest_month[2:4]}.{latest_month[5:7]}"
    taken = [
        int(tag.rsplit(".", 1)[1])
        for tag in tags
        if tag.startswith(f"{PREFIX}{month}.") and tag.rsplit(".", 1)[1].isdigit()
    ]
    return f"{PREFIX}{month}.{max(taken) + 1 if taken else 0}"


def notes(
    tag: str,
    previous: str | None,
    summary: dict,
    price_range: dict,
    snapshot: dict,
    windows: pd.DataFrame,
    train_months: int,
) -> str:
    """The release notes, in Markdown: what the model is, how good, the files, notices.

    Args:
        tag: This release's name.
        previous: The previous release's name, to link what changed (None if first).
        summary: metrics/summary.json.
        price_range: metrics/price_range.json.
        snapshot: data/raw/snapshot.json.
        windows: metrics/windows.csv, for the test period's months.
        train_months: How many months the model learns from (params.yaml).
    """
    latest = pd.Period(price_range["latest_month"], freq="M")
    first = latest - (train_months - 1)
    test = windows.query("estimator == 'model' and period == 'test'")["month"]
    test_first, test_last = (pd.Period(m, freq="M") for m in (test.min(), test.max()))

    def month(period: pd.Period) -> str:
        return period.strftime("%B %Y")

    scores = summary["model"]["test"]
    accessed = snapshot["accessed_at"][:10]
    changes = (
        f"[Changes since {previous.removeprefix(PREFIX)}]"
        f"({REPO}/compare/{previous}...{tag})"
        if previous
        else "First automatic release."
    )
    return f"""Published automatically: this commit changed the model that ships (ADR-0011). {changes}

| | |
|---|---|
| Learned from | Resale transactions registered from {month(first)} to {month(latest)} |
| Data as of | {pd.Timestamp(accessed):%-d %B %Y} |
| Typical error | Half of the estimates within {scores["mdape"]:.1%} of the resale price, 9 in 10 within {scores["p90_ape"]:.1%} |
| Price range | {1 - price_range["low"]:.1%} below the estimate to {price_range["high"] - 1:.1%} above, meant to contain {price_range["share"]:.0%} of resale prices ({price_range["test_coverage"]:.1%} on the test period) |

Scores come from a rolling backtest over the {len(test)} months from {month(test_first)} to {month(test_last)}. [How the model was built and tested]({REPO}/blob/main/projects/01-hdb-resale/README.md).

## Files

| File | What it is |
|---|---|
| `model.pkl` | The trained model |
| `places.json` | Streets and blocks with past sales, their town and lease start year |
| `price_range.json` | The price range and its coverage |
| `snapshot.json` | Where and when the source data was downloaded |
| `SHA256SUMS` | Fingerprints, to check the files above |

`model.pkl` is a Python pickle: loading one runs code, so check its fingerprint first. It needs the library versions in this tag's `uv.lock`.

## Notices

Not affiliated with or endorsed by the Housing & Development Board (HDB) or any Singapore government agency. Estimates are statistical, based on past resale transactions, and are not valuations or financial advice.

Contains information from {DATASET} accessed on {accessed} from data.gov.sg (Housing & Development Board), which is made available under the terms of the {LICENCE}.
"""


def run(base: str, notes_path: Path, params_path: Path = Path("params.yaml")) -> None:
    """Print the release to make for HEAD, if any, and write its notes.

    Prints nothing when the shipped files' fingerprints are those of `base`.
    Otherwise prints the release's name, and writes its notes to `notes_path`.

    Args:
        base: The commit to compare with, e.g. the one before the push.
        notes_path: Where to write the release notes.
        params_path: The settings file, for how many months the model learns from.
    """
    current = shipped(yaml.safe_load(Path("dvc.lock").read_text()))
    before = shipped(yaml.safe_load(_git("show", f"{base}:./dvc.lock")))
    if current == before:
        return

    tags = _git("tag", "--list", f"{PREFIX}*").split()
    price_range = json.loads(PRICE_RANGE.read_text())
    tag = name(price_range["latest_month"], tags)
    released = sorted(tags, key=_version)
    notes_path.write_text(
        notes(
            tag,
            released[-1] if released else None,
            json.loads(SUMMARY.read_text()),
            price_range,
            json.loads(SNAPSHOT_INFO.read_text()),
            pd.read_csv(WINDOWS),
            load_params(params_path)["model"]["train_months"],
        )
    )
    print(tag)


def _version(tag: str) -> tuple[int, ...]:
    """Sort key: the tag of release 26.10.2 sorts as (26, 10, 2)."""
    return tuple(int(part) for part in tag.removeprefix(PREFIX).split("."))


def _git(*command: str) -> str:
    """Run git, fail loudly if it fails, and return what it prints."""
    return subprocess.run(
        ["git", *command], capture_output=True, text=True, check=True
    ).stdout
