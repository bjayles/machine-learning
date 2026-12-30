"""Tests for automatic releases: when, under which name, with which notes (ADR-0011)."""

import json

import pandas as pd
import pytest
import yaml

from hdb_resale import release
from hdb_resale.release import name, notes, shipped


def lock(model: str = "m1", places: str = "p1", price_range: str = "r1") -> dict:
    """A dvc.lock reduced to the outputs that matter, plus one that doesn't ship."""
    return {
        "stages": {
            "train": {"outs": [{"path": "models/model.pkl", "md5": model}]},
            "places": {"outs": [{"path": "models/places.json", "md5": places}]},
            "price-range": {
                "outs": [{"path": "metrics/price_range.json", "md5": price_range}]
            },
            "evaluate": {"outs": [{"path": "metrics/windows.csv", "md5": "w1"}]},
            "clean": {"deps": [{"path": "data/raw/resale.csv", "md5": "d1"}]},
        }
    }


def test_shipped_keeps_only_the_files_that_ship():
    assert shipped(lock()) == {
        "models/model.pkl": "m1",
        "models/places.json": "p1",
        "metrics/price_range.json": "r1",
    }


def test_shipped_lists_what_an_older_lock_has():
    old = {"stages": {"train": {"outs": [{"path": "models/model.pkl", "md5": "m0"}]}}}
    assert shipped(old) == {"models/model.pkl": "m0"}


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ([], "hdb-resale_26.10.0"),  # first release of a month
        (["hdb-resale_26.09.0", "hdb-resale_26.09.2"], "hdb-resale_26.10.0"),
        (["hdb-resale_26.10.0", "hdb-resale_26.10.1"], "hdb-resale_26.10.2"),
        (["hdb-resale_26.10.9", "hdb-resale_26.10.10"], "hdb-resale_26.10.11"),
        (["other_26.10.4", "hdb-resale_26.10.x"], "hdb-resale_26.10.0"),  # ignored
    ],
)
def test_name_counts_the_releases_of_the_latest_month_learned(tags, expected):
    assert name("2026-10", tags) == expected


def test_notes_describe_the_model_and_carry_the_attribution():
    windows = pd.DataFrame(
        {
            "estimator": ["model", "model", "baseline"],
            "period": ["test", "test", "test"],
            "month": ["2025-11", "2026-10", "2026-10"],
        }
    )
    text = notes(
        "hdb-resale_26.10.0",
        "hdb-resale_26.09.2",
        {"model": {"test": {"mdape": 0.031419, "p90_ape": 0.086776}}},
        {
            "low": 0.931723,
            "high": 1.065858,
            "share": 0.8,
            "test_coverage": 0.791268,
            "latest_month": "2026-10",
            "street_or_town": {"low": 0.9, "high": 1.1, "test_coverage": 0.78},
        },
        {"accessed_at": "2026-11-15T02:03:04+00:00"},
        windows,
        train_months=24,
    )

    assert "registered from November 2024 to October 2026" in text
    assert "| Data as of | 15 November 2026 |" in text
    assert "within 3.1% of the resale price, 9 in 10 within 8.7%" in text
    assert "6.8% below the estimate to 6.6% above" in text
    assert "without a recent sale | 10.0% below the estimate to 10.0% above" in text
    assert "over the 2 months from November 2025 to October 2026" in text
    assert "compare/hdb-resale_26.09.2...hdb-resale_26.10.0" in text
    # The licence's attribution, with this snapshot's access date
    assert "accessed on 2026-11-15 from data.gov.sg" in text
    assert "Singapore Open Data Licence version 1.0" in text
    assert "Not affiliated with or endorsed by" in text


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project folder with the committed metrics; git answers from `history`."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "metrics").mkdir()
    (tmp_path / "data/raw").mkdir(parents=True)
    (tmp_path / "dvc.lock").write_text(yaml.safe_dump(lock(model="m2")))
    (tmp_path / "params.yaml").write_text("model:\n  train_months: 24\n")
    (tmp_path / "metrics/summary.json").write_text(
        json.dumps({"model": {"test": {"mdape": 0.03, "p90_ape": 0.09}}})
    )
    (tmp_path / "metrics/price_range.json").write_text(
        json.dumps(
            {
                "low": 0.93,
                "high": 1.07,
                "share": 0.8,
                "test_coverage": 0.79,
                "latest_month": "2026-10",
            }
        )
    )
    (tmp_path / "data/raw/snapshot.json").write_text(
        json.dumps({"accessed_at": "2026-11-15T02:03:04+00:00"})
    )
    pd.DataFrame(
        {"estimator": ["model"], "period": ["test"], "month": ["2026-10"]}
    ).to_csv(tmp_path / "metrics/windows.csv", index=False)

    history = {
        "show": yaml.safe_dump(lock(model="m1")),
        "tag": "hdb-resale_26.09.2\nhdb-resale_26.09.10\nhdb-resale_26.09.0\n",
    }
    monkeypatch.setattr(release, "_git", lambda command, *args: history[command])
    # Tested on its own below
    monkeypatch.setattr(
        release,
        "_changes_since",
        lambda previous, *_: f"## What changed since {previous}\n",
    )
    return tmp_path, history


def test_run_names_the_release_when_the_model_changed(project, capsys):
    folder, _ = project

    release.run("HEAD~1", folder / "notes.md")

    assert capsys.readouterr().out == "hdb-resale_26.10.0\n"
    # The previous release is the highest version, not the last in text order
    text = (folder / "notes.md").read_text()
    assert "Changes since 26.09.10" in text
    # What changed comes before what the release is
    assert text.index("What changed since") < text.index("## This release")


def test_run_makes_no_release_when_nothing_that_ships_changed(project, capsys):
    folder, history = project
    history["show"] = yaml.safe_dump(lock(model="m2"))

    release.run("HEAD~1", folder / "notes.md")

    assert capsys.readouterr().out == ""
    assert not (folder / "notes.md").exists()


def test_run_releases_new_code_with_the_same_model_when_asked(project, capsys):
    folder, history = project
    history["show"] = yaml.safe_dump(lock(model="m2"))

    release.run("HEAD~1", folder / "notes.md", always=True)

    assert capsys.readouterr().out == "hdb-resale_26.10.0\n"
    text = (folder / "notes.md").read_text()
    assert "the model is the same" in text
    assert "changed the model that ships" not in text


BEFORE = {
    "summary": {"mdape": 0.032, "p90_ape": 0.09, "log_mae": 0.042, "bias": -0.001},
    "price_range": {"low": 0.93, "high": 1.07, "test_coverage": 0.79},
    "latest_month": "2026-09",
}


def after(**summary) -> dict:
    return {
        "summary": {**BEFORE["summary"], **summary},
        "price_range": {"low": 0.92, "high": 1.08, "test_coverage": 0.78},
        "latest_month": "2026-11",
    }


def test_what_changed_says_it_in_plain_words_then_details():
    text = release.what_changed(
        "hdb-resale_26.09.2",
        BEFORE,
        after(log_mae=0.046),
        revised=(0, 11),
        method=[release.Change(54, "Estimates now record their location level.")],
    )

    assert text.startswith("## What changed since 26.09.2")
    assert (
        "**In short:** The model learned from 2 more months of sales, up to November"
        " 2026. The way the model is built changed (see Method). Accuracy is slightly"
        " worse: an average gap of 4.6%, from 4.2%."
    ) in text
    assert (
        "**Data:** Sales up to November 2026, from September 2026. HDB corrected months"
        " already downloaded: none added, 11 sales removed." in text
    )
    assert "- Estimates now record their location level. (#54)" in text
    assert "| Average gap between estimate and price | 4.2% | 4.6% |" in text
    assert "| Width of the price range | 14.0% | 16.0% |" in text


def test_what_changed_when_little_changed():
    text = release.what_changed(
        "hdb-resale_26.09.2",
        BEFORE,
        {**after(log_mae=0.0425), "latest_month": "2026-09"},
        revised=(0, 0),
        method=[],
    )

    assert "learned from the same months of sales" in text
    assert "didn't change" in text
    assert "Accuracy is about the same: an average gap of 4.2%." in text
    assert "HDB made no corrections" in text
    assert "**Method:** no change." in text


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            "Summary\n\nRelease note: Wider ranges at street level.\n",
            "Wider ranges at street level.",
        ),
        ("No line here", "The PR title"),
        ("Release note: none\n", "The PR title"),  # the template, left as is
        ("Release note:\n\nTested by hand.", "The PR title"),  # emptied
        (None, "The PR title"),
    ],
)
def test_release_note_is_the_authors_line_or_the_title(body, expected):
    assert release.release_note(body, "The PR title") == expected


def test_revisions_count_each_refresh_once_since_the_previous_release(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "monitoring").mkdir()
    pd.DataFrame(
        {
            "month": ["2026-09", "2026-10", "2026-11"],
            "data_accessed": ["2026-10-15", "2026-12-26", "2026-12-26"],
            "past_rows_added": [5, 0, 0],
            "past_rows_removed": [5, 11, 11],
        }
    ).to_csv(tmp_path / "monitoring/record.csv", index=False)
    # The previous release already had September
    monkeypatch.setattr(release, "_git", lambda *args: "month\n2026-09\n")

    assert release._revisions_since("hdb-resale_26.09.2") == (0, 11)


def test_method_changes_are_the_prs_that_touched_the_pipeline(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "dvc.yaml").write_text(
        "stages:\n  train:\n    deps:\n      - src/hdb_resale/models.py\n"
        "      - metrics/summary.json\n"
    )
    git = {
        "rev-parse": "projects/01-hdb-resale/\n",
        "log": "c3 Merge pull request #61 from x/upkeep\nc2 Merge pull request #60 from x/monthly-refresh\nc1 Merge pull request #59 from x/model\n",
    }
    files = {
        "c1": "projects/01-hdb-resale/src/hdb_resale/models.py\n",
        "c2": "projects/01-hdb-resale/metrics/summary.json\n",
        "c3": "projects/01-hdb-resale/uv.lock\n",
    }
    monkeypatch.setattr(
        release,
        "_git",
        lambda command, *args: files[args[-1]] if command == "diff" else git[command],
    )
    monkeypatch.setattr(
        release,
        "_gh",
        lambda *args: json.dumps(
            {"title": "Model PR", "body": "Release note: Better at street level."}
        ),
    )

    assert release._method_changes("hdb-resale_26.09.2") == [
        release.Change(59, "Better at street level."),
        release.Change(61, "Better at street level."),
    ]
