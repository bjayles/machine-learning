"""Tests for downloading a snapshot, against a fake data.gov.sg (no network).

The fake answers the three calls ingest() makes: initiate-download, poll-download
(until the file is ready), then the file itself.
"""

import hashlib
import json

import httpx
import pytest

from hdb_resale import ingest as ingest_module
from hdb_resale.ingest import ingest

CSV = b"month,town,resale_price\n2017-01,ANG MO KIO,232000\n2017-01,BEDOK,250000\n"
FILE_URL = "https://files.example.com/resale.csv"


def fake_data_gov(
    statuses=("DOWNLOAD_PENDING", "DOWNLOAD_SUCCESS"), file_status=200, rate_limits=0
):
    """A fake data.gov.sg: poll-download answers `statuses` in turn, then the file.

    Args:
        statuses: What each poll-download call reports.
        file_status: HTTP status of the file download.
        rate_limits: How many first calls are refused with 429 (too many requests).
    """
    polls = iter(statuses)
    calls = {"rate_limited": 0}

    def handle(request: httpx.Request) -> httpx.Response:
        if calls["rate_limited"] < rate_limits:
            calls["rate_limited"] += 1
            return httpx.Response(429)
        if request.url.path.endswith("/initiate-download"):
            return httpx.Response(200, json={"code": 0, "data": {}})
        if request.url.path.endswith("/poll-download"):
            data = {"status": next(polls), "url": FILE_URL}
            return httpx.Response(200, json={"code": 0, "data": data})
        if str(request.url) == FILE_URL:
            headers = {"Last-Modified": "Mon, 12 Oct 2026 19:06:44 GMT"}
            return httpx.Response(file_status, content=CSV, headers=headers)
        return httpx.Response(404)

    return httpx.MockTransport(handle)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """Skip the waits between polls and after rate limits."""
    monkeypatch.setattr(ingest_module.time, "sleep", lambda seconds: None)


def test_ingest_saves_the_file_unmodified_with_its_id_card(tmp_path):
    metadata = ingest(tmp_path, transport=fake_data_gov())

    # Byte for byte as published
    assert (tmp_path / "resale.csv").read_bytes() == CSV
    # The "ID card", in snapshot.json and returned
    assert json.loads((tmp_path / "snapshot.json").read_text()) == metadata
    assert metadata["sha256"] == hashlib.sha256(CSV).hexdigest()
    assert metadata["size_bytes"] == len(CSV)
    assert metadata["rows"] == 2
    assert metadata["columns"] == ["month", "town", "resale_price"]
    assert metadata["source_last_modified"] == "2026-10-12T19:06:44+00:00"


def test_ingest_waits_out_rate_limits(tmp_path):
    ingest(tmp_path, transport=fake_data_gov(rate_limits=2))

    assert (tmp_path / "resale.csv").read_bytes() == CSV


def test_ingest_stops_when_data_gov_cannot_prepare_the_file(tmp_path):
    with pytest.raises(RuntimeError, match="could not prepare"):
        ingest(tmp_path, transport=fake_data_gov(statuses=["DOWNLOAD_FAILED"]))

    assert not (tmp_path / "resale.csv").exists()


def test_ingest_gives_up_when_the_file_is_never_ready(tmp_path):
    never_ready = ["DOWNLOAD_PENDING"] * ingest_module.MAX_POLLS

    with pytest.raises(TimeoutError):
        ingest(tmp_path, transport=fake_data_gov(statuses=never_ready))


def test_failed_download_leaves_no_snapshot(tmp_path):
    with pytest.raises(httpx.HTTPStatusError):
        ingest(tmp_path, transport=fake_data_gov(file_status=500))

    # Neither the snapshot nor a half-written one
    assert list(tmp_path.iterdir()) == []


def test_ingest_stops_when_the_api_reports_an_error(tmp_path):
    # HTTP 200, but the body says the call failed (as data.gov.sg reports errors)
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 1, "errorMsg": "Dataset not found"})

    with pytest.raises(RuntimeError, match="Dataset not found"):
        ingest(tmp_path, transport=httpx.MockTransport(handle))
