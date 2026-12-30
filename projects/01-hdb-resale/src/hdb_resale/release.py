"""Automatic releases: does this commit ship a new model, under which name, with which notes?

Every push to main runs `hdb-resale release` (.github/workflows/hdb-resale-release.yml).
A release is made when a merge changes what ships with the model, according to the
fingerprints in dvc.lock: the model, the table of places, the price range. Changes that
don't touch them (docs, tests) make no release (ADR-0011), unless one is asked for by
hand to ship new code with the same model.

Its name is `hdb-resale_YY.MM.N`: YY.MM is the latest month the model learned from, N
counts the releases made from it. Its notes are written from the committed metrics, and
start with what changed since the previous release: in short, in plain words, then the
data, the method (each merged PR's "Release note:" line) and the results, before and
after. The sentences come from templates, the PR lines from their authors: nothing is
published that wasn't reviewed.
"""

import io
import json
import re
import subprocess
from pathlib import Path
from typing import NamedTuple

import pandas as pd
import yaml

from hdb_resale.monitoring import RECORD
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


class Change(NamedTuple):
    """A merged PR that changed how the model is built: its number and release note."""

    number: int
    note: str


def _coarse_row(price_range: dict) -> str:
    """The table row for the street-or-town range, if the release has one."""
    if "street_or_town" not in price_range:
        return ""
    coarse = price_range["street_or_town"]
    return (
        f"| Price range, block without a recent sale | {1 - coarse['low']:.1%} below"
        f" the estimate to {coarse['high'] - 1:.1%} above: the estimate rests on the"
        f" street or the town, less precise ({coarse['test_coverage']:.1%} on the"
        " test period) |\n"
    )


def what_changed(
    previous: str,
    before: dict,
    after: dict,
    revised: tuple[int, int],
    method: list[Change],
) -> str:
    """The "What changed" section of the notes, in Markdown.

    Args:
        previous: The previous release's name.
        before: The previous release's `summary` (summary.json's test scores of the
            model), `price_range` and `latest_month`.
        after: The same for this release.
        revised: Sales HDB added to and removed from months already downloaded since.
        method: The merged PRs that changed the pipeline's code or settings since.
    """
    old, new = (pd.Period(x["latest_month"], freq="M") for x in (before, after))
    months = (new - old).n
    if months > 0:
        data = (
            f"The model learned from {months} more month{'s' if months > 1 else ''} of"
            f" sales, up to {new.strftime('%B %Y')}."
        )
        sales = f"Sales up to {new.strftime('%B %Y')}, from {old.strftime('%B %Y')}."
    else:
        data = "The model learned from the same months of sales."
        sales = f"The same sales, up to {new.strftime('%B %Y')}."
    added, removed = revised
    if added or removed:
        corrections = (
            f"HDB corrected months already downloaded: {_sales(added)} added,"
            f" {_sales(removed)} removed."
        )
    else:
        corrections = "HDB made no corrections to months already downloaded."
    how = (
        "The way the model is built changed (see Method)."
        if method
        else "The way the model is built didn't change."
    )
    gap_before, gap_after = (x["summary"]["log_mae"] for x in (before, after))
    if abs(gap_after - gap_before) < 0.001:
        accuracy = f"Accuracy is about the same: an average gap of {gap_after:.1%}."
    else:
        word = "better" if gap_after < gap_before else "worse"
        accuracy = (
            f"Accuracy is slightly {word}: an average gap of {gap_after:.1%}, from"
            f" {gap_before:.1%}."
        )

    rows = [
        ("Typical error (half the estimates within)", "mdape", "summary", "{:.1%}"),
        ("9 in 10 estimates within", "p90_ape", "summary", "{:.1%}"),
        ("Average gap between estimate and price", "log_mae", "summary", "{:.1%}"),
        ("Bias (> 0: estimates too low)", "bias", "summary", "{:+.1%}"),
        (
            "Prices inside the range, test period",
            "test_coverage",
            "price_range",
            "{:.1%}",
        ),
    ]
    table = [f"| | {previous.removeprefix(PREFIX)} | This release |", "|---|---|---|"]
    for label, key, source, fmt in rows:
        table.append(
            f"| {label} | {fmt.format(before[source][key])} |"
            f" {fmt.format(after[source][key])} |"
        )
    width = [
        x["price_range"]["high"] - x["price_range"]["low"] for x in (before, after)
    ]
    table.append(f"| Width of the price range | {width[0]:.1%} | {width[1]:.1%} |")

    lines = [
        f"## What changed since {previous.removeprefix(PREFIX)}",
        "",
        f"**In short:** {data} {how} {accuracy}",
        "",
        f"**Data:** {sales} {corrections}",
        "",
        "**Method:**" + ("" if method else " no change."),
    ]
    lines += [f"- {change.note} (#{change.number})" for change in method]
    lines += ["", "**Results**, on the test period:", "", *table, ""]
    return "\n".join(lines)


def release_note(body: str, title: str) -> str:
    """A PR's plain-words "Release note:" line, or its title if it has none.

    The PR template starts with "Release note: none": left as is, or emptied, it counts
    as no line.
    """
    # Spaces, not any blank: an empty line must not take the next line's text
    found = re.search(r"^Release note:[ \t]*(.*)$", body or "", flags=re.MULTILINE)
    note = found.group(1).strip() if found else ""
    return title if note.lower().rstrip(".") in ("", "none") else note


def _sales(count: int) -> str:
    return "none" if count == 0 else f"{count} sale{'s' if count > 1 else ''}"


def notes(
    tag: str,
    previous: str | None,
    summary: dict,
    price_range: dict,
    snapshot: dict,
    windows: pd.DataFrame,
    train_months: int,
    changes_section: str = "",
    model_changed: bool = True,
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
        changes_section: `what_changed()`, placed first (empty for the first release).
        model_changed: False for a release made by hand to ship new code only.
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
    reason = (
        "Published automatically: this commit changed the model that ships (ADR-0011)."
        if model_changed
        else "Started by hand to ship new code: the model is the same (ADR-0011)."
    )
    return f"""{reason} {changes}

{changes_section}## This release

| | |
|---|---|
| Learned from | Resale transactions registered from {month(first)} to {month(latest)} |
| Data as of | {pd.Timestamp(accessed):%-d %B %Y} |
| Typical error | Half of the estimates within {scores["mdape"]:.1%} of the resale price, 9 in 10 within {scores["p90_ape"]:.1%} |
| Price range | {1 - price_range["low"]:.1%} below the estimate to {price_range["high"] - 1:.1%} above, meant to contain {price_range["share"]:.0%} of resale prices ({price_range["test_coverage"]:.1%} on the test period) |
{_coarse_row(price_range)}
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


def run(
    base: str,
    notes_path: Path,
    params_path: Path = Path("params.yaml"),
    *,
    always: bool = False,
) -> None:
    """Print the release to make for HEAD, if any, and write its notes.

    Prints nothing when the shipped files' fingerprints are those of `base`, unless
    `always`.
    Otherwise prints the release's name, and writes its notes to `notes_path`.

    Args:
        base: The commit to compare with, e.g. the one before the push.
        notes_path: Where to write the release notes.
        params_path: The settings file, for how many months the model learns from.
        always: Make a release even if the model didn't change, to ship new code.
    """
    current = shipped(yaml.safe_load(Path("dvc.lock").read_text()))
    before = shipped(yaml.safe_load(_git("show", f"{base}:./dvc.lock")))
    model_changed = current != before
    if not model_changed and not always:
        return

    tags = _git("tag", "--list", f"{PREFIX}*").split()
    price_range = json.loads(PRICE_RANGE.read_text())
    tag = name(price_range["latest_month"], tags)
    released = sorted(tags, key=_version)
    previous = released[-1] if released else None
    summary = json.loads(SUMMARY.read_text())
    notes_path.write_text(
        notes(
            tag,
            previous,
            summary,
            price_range,
            json.loads(SNAPSHOT_INFO.read_text()),
            pd.read_csv(WINDOWS),
            load_params(params_path)["model"]["train_months"],
            _changes_since(previous, summary, price_range) if previous else "",
            model_changed,
        )
    )
    print(tag)


def _changes_since(previous: str, summary: dict, price_range: dict) -> str:
    """Gather what `what_changed()` needs: the previous release, revisions, PRs."""
    old_range = json.loads(_git("show", f"{previous}:./{PRICE_RANGE}"))
    old_summary = json.loads(_git("show", f"{previous}:./{SUMMARY}"))
    before = {
        "summary": old_summary["model"]["test"],
        "price_range": old_range,
        "latest_month": old_range["latest_month"],
    }
    after = {
        "summary": summary["model"]["test"],
        "price_range": price_range,
        "latest_month": price_range["latest_month"],
    }
    return what_changed(
        previous, before, after, _revisions_since(previous), _method_changes(previous)
    )


def _revisions_since(previous: str) -> tuple[int, int]:
    """Sales HDB added and removed in past months, per monitoring/record.csv."""
    if not RECORD.exists():
        return 0, 0
    record = pd.read_csv(RECORD, dtype={"month": str})
    try:
        known = pd.read_csv(
            io.StringIO(_git("show", f"{previous}:./{RECORD}")), dtype={"month": str}
        )["month"]
    except subprocess.CalledProcessError:  # the release predates monitoring
        known = pd.Series(dtype=str)
    new = record[~record["month"].isin(known)]
    # One count per refresh: every month a refresh scores carries its revisions
    per_refresh = new.drop_duplicates("data_accessed")
    return int(per_refresh["past_rows_added"].sum()), int(
        per_refresh["past_rows_removed"].sum()
    )


def _method_changes(previous: str) -> list[Change]:
    """The PRs merged since `previous` that changed the pipeline's code or settings.

    That is the code a stage depends on in dvc.yaml (not its data or metrics, which
    every monthly refresh changes), params.yaml, dvc.yaml itself, or uv.lock (a new
    library version can change estimates).
    """
    prefix = _git("rev-parse", "--show-prefix").strip()
    stages = yaml.safe_load(Path("dvc.yaml").read_text())["stages"].values()
    method = {
        f"{prefix}{dep}"
        for stage in stages
        for dep in stage.get("deps", [])
        if dep.startswith("src/")
    }
    method |= {f"{prefix}params.yaml", f"{prefix}dvc.yaml", f"{prefix}uv.lock"}
    changes = []
    merges = _git(
        "log", "--merges", "--first-parent", "--format=%H %s", f"{previous}..HEAD"
    )
    for line in reversed(merges.splitlines()):
        commit, subject = line.split(" ", 1)
        number = re.search(r"#(\d+)", subject)
        files = set(_git("diff", "--name-only", f"{commit}^1", commit).split())
        if number and files & method:
            pr = json.loads(_gh("pr", "view", number.group(1), "--json", "title,body"))
            changes.append(
                Change(int(number.group(1)), release_note(pr["body"], pr["title"]))
            )
    return changes


def _gh(*command: str) -> str:
    """Run the GitHub CLI (GH_TOKEN in CI), fail loudly, return what it prints."""
    return subprocess.run(
        ["gh", *command], capture_output=True, text=True, check=True
    ).stdout


def _version(tag: str) -> tuple[int, ...]:
    """Sort key: the tag of release 26.10.2 sorts as (26, 10, 2)."""
    return tuple(int(part) for part in tag.removeprefix(PREFIX).split("."))


def _git(*command: str) -> str:
    """Run git, fail loudly if it fails, and return what it prints."""
    return subprocess.run(
        ["git", *command], capture_output=True, text=True, check=True
    ).stdout
