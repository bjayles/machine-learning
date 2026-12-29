"""Sort the results CI made for a PR: what goes to git, what goes to the DVC storage.

The "make results" workflow has two halves (project ADR-0015). The first runs the PR's
code and has no right to publish; the second publishes and never runs that code. This
module is the second half's: it treats the files it receives as untrusted data, checks
each one, and places it. It follows the PR's dvc.yaml, as DVC would:

    cache: false   small text files, committed to the PR (the metrics)
    push: false    rebuilt by a rerun, kept nowhere
    otherwise      stored under the file's fingerprint (the model, the table of places)
"""

import hashlib
import re
import shutil
from pathlib import Path

import yaml

LOCK = "dvc.lock"

# Where results may be: a plain file name in one of these folders, nothing else
ALLOWED = re.compile(r"(metrics|models)/[A-Za-z0-9_][A-Za-z0-9_.-]*")


def destinations(pipeline: dict) -> dict[str, str]:
    """Say where each of the pipeline's outputs goes.

    Args:
        pipeline: dvc.yaml, parsed.

    Returns:
        {path: "git" or "storage"}, without the outputs that are kept nowhere.
    """
    found = {}
    for stage in pipeline["stages"].values():
        for kind in ("outs", "metrics"):
            for out in stage.get(kind, []):
                # Either a plain path, or {path: {options}}
                path, options = (
                    (out, {}) if isinstance(out, str) else next(iter(out.items()))
                )
                if options.get("cache") is False:
                    found[path] = "git"
                elif options.get("push") is not False:
                    found[path] = "storage"
    return found


def place(results: Path, project: Path, store: Path) -> dict[str, str]:
    """Check each result against dvc.lock, and copy it where it goes.

    Args:
        results: The folder holding what the run made: dvc.lock, metrics/, models/.
        project: The PR's project folder, whose dvc.yaml is followed. The files for git
            are copied there.
        store: Where to lay out the files for the DVC storage, as DVC names them: the
            first two characters of the fingerprint, then the rest.

    Returns:
        `destinations()`, once every file is placed.

    Raises:
        ValueError: A path outside the allowed folders, a missing file, a link, or a
            file that isn't the one dvc.lock describes. Nothing is copied then.
    """
    lock_file = _plain_file(results, LOCK)
    lock = yaml.safe_load(lock_file.read_text())
    fingerprints = {
        out["path"]: out["md5"]
        for stage in lock["stages"].values()
        for out in stage.get("outs", [])
    }
    wanted = destinations(yaml.safe_load((project / "dvc.yaml").read_text()))

    # Check everything before copying anything
    for path in wanted:
        if not ALLOWED.fullmatch(path):
            raise ValueError(f"{path}: results may only be in metrics/ or models/")
        if path not in fingerprints:
            raise ValueError(f"{path}: not in {LOCK}")
        content = _plain_file(results, path).read_bytes()
        # DVC's fingerprint; it identifies the file, the seal is what protects it
        if (
            hashlib.md5(content, usedforsecurity=False).hexdigest()
            != (fingerprints[path])
        ):
            raise ValueError(f"{path}: not the file {LOCK} describes")

    for path, destination in wanted.items():
        if destination == "git":
            _replace(results / path, project, path)
        else:
            md5 = fingerprints[path]
            target = store / md5[:2] / md5[2:]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(results / path, target)
    _replace(lock_file, project, LOCK)
    return wanted


def run(results: Path, project: Path, store: Path) -> None:
    """Place the results, and say where each one goes."""
    for path, destination in place(results, project, store).items():
        print(f"{destination:>7}  {path}")


def _plain_file(folder: Path, path: str) -> Path:
    """The file at `path` in `folder`, refusing links and missing files."""
    file = folder / path
    if file.is_symlink() or file.parent.is_symlink() or not file.is_file():
        raise ValueError(f"{path}: missing, or not a plain file")
    return file


def _replace(source: Path, project: Path, path: str) -> None:
    """Copy a file into the PR's project, never through a link the PR might contain."""
    target = project / path
    if target.parent.resolve() != (project.resolve() / path).parent:
        raise ValueError(f"{path}: its folder is a link")
    target.parent.mkdir(exist_ok=True)
    target.unlink(missing_ok=True)
    shutil.copyfile(source, target)
