"""Tests for sorting the results CI made (project ADR-0015)."""

import hashlib
from pathlib import Path

import pytest
import yaml

from hdb_resale import results
from hdb_resale.results import destinations, place

PIPELINE = {
    "stages": {
        "clean": {"outs": [{"data/interim/resale.parquet": {"push": False}}]},
        "evaluate": {
            "metrics": [{"metrics/summary.json": {"cache": False}}],
            "outs": [{"metrics/windows.csv": {"cache": False}}],
        },
        "train": {"outs": ["models/model.pkl"]},
    }
}
FILES = {
    "metrics/summary.json": b"{}",
    "metrics/windows.csv": b"month\n",
    "models/model.pkl": b"a model",
}


def md5(content: bytes) -> str:
    return hashlib.md5(content, usedforsecurity=False).hexdigest()


@pytest.fixture
def folders(tmp_path) -> tuple[Path, Path, Path]:
    """What the run made, the PR's project, and an empty store."""
    made, project, store = (tmp_path / n for n in ("made", "project", "store"))
    for folder in (made, project):
        for sub in ("metrics", "models"):
            (folder / sub).mkdir(parents=True)
    for path, content in FILES.items():
        (made / path).write_bytes(content)
    outs = [{"path": p, "md5": md5(c)} for p, c in FILES.items()]
    (made / "dvc.lock").write_text(yaml.safe_dump({"stages": {"all": {"outs": outs}}}))
    (project / "dvc.yaml").write_text(yaml.safe_dump(PIPELINE))
    (project / "metrics/summary.json").write_text("old")
    return made, project, store


def test_destinations_follow_dvc_yaml():
    assert destinations(PIPELINE) == {
        "metrics/summary.json": "git",
        "metrics/windows.csv": "git",
        "models/model.pkl": "storage",
    }


def test_destinations_match_this_projects_pipeline():
    pipeline = yaml.safe_load((Path(__file__).parents[1] / "dvc.yaml").read_text())
    found = destinations(pipeline)

    assert found["models/model.pkl"] == found["models/places.json"] == "storage"
    assert found["metrics/summary.json"] == found["metrics/price_range.json"] == "git"
    assert all(results.ALLOWED.fullmatch(path) for path in found)


def test_run_places_metrics_in_git_and_the_model_in_storage(folders, capsys):
    made, project, store = folders
    results.run(made, project, store)

    assert (project / "metrics/summary.json").read_bytes() == b"{}"
    assert (project / "dvc.lock").read_text() == (made / "dvc.lock").read_text()
    # The model goes to the store only, named after its fingerprint
    assert not (project / "models/model.pkl").exists()
    name = md5(FILES["models/model.pkl"])
    stored = [p for p in store.rglob("*") if p.is_file()]
    assert stored == [store / name[:2] / name[2:]]
    assert "storage  models/model.pkl" in capsys.readouterr().out


def test_place_refuses_a_file_that_isnt_the_one_in_the_lock(folders):
    made, project, store = folders
    (made / "models/model.pkl").write_bytes(b"another model")

    with pytest.raises(ValueError, match="not the file"):
        place(made, project, store)
    # Nothing was copied, not even the files that were fine
    assert (project / "metrics/summary.json").read_text() == "old"
    assert not store.exists()


def test_place_refuses_a_missing_file_and_one_the_lock_doesnt_list(folders):
    made, project, store = folders
    (made / "metrics/windows.csv").unlink()
    with pytest.raises(ValueError, match="missing"):
        place(made, project, store)

    (made / "dvc.lock").write_text(yaml.safe_dump({"stages": {}}))
    with pytest.raises(ValueError, match=r"not in dvc\.lock"):
        place(made, project, store)


@pytest.mark.parametrize(
    "path",
    ["src/hdb_resale/cli.py", "metrics/../../x", "/etc/passwd", "models/.gitignore"],
)
def test_place_refuses_paths_outside_the_results_folders(folders, path):
    made, project, store = folders
    pipeline = {"stages": {"train": {"outs": [path]}}}
    (project / "dvc.yaml").write_text(yaml.safe_dump(pipeline))

    with pytest.raises(ValueError, match="may only be in"):
        place(made, project, store)


def test_place_never_follows_links(folders, tmp_path):
    made, project, store = folders
    outside = tmp_path / "outside"
    outside.write_text("untouched")

    # A link in the PR is replaced, not written through
    (project / "metrics/windows.csv").symlink_to(outside)
    place(made, project, store)
    assert outside.read_text() == "untouched"

    # A folder that is a link is refused
    (project / "metrics").rename(project / "elsewhere")
    (project / "metrics").symlink_to(project / "elsewhere")
    with pytest.raises(ValueError, match="folder is a link"):
        place(made, project, store)

    # So is a link among the results
    (made / "models/model.pkl").unlink()
    (made / "models/model.pkl").symlink_to(outside)
    with pytest.raises(ValueError, match="not a plain file"):
        place(made, project, store)
