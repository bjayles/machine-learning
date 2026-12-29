"""The model-quality gate: may this change reach main? (project ADR-0008).

It reads the metrics committed with the change, once DVC confirms they are fresh
(dvc.lock matches the code, params and metrics). That CI made them, not a laptop, is
checked apart, by the seal on dvc.lock (ADR-0015). It then
compares them with main's:

    fresh               dvc.lock matches the code, params and metrics committed
    one change at once  a data refresh doesn't also change the model's code or params
    no regression       validation log-space MAE at most main's + TOLERANCE (same data only)
    good enough         the test period passes the ADR-0006 threshold

Only the last two can be overridden, deliberately and with a written reason: stale
metrics or a mixed change are never what anyone meant to merge.
"""

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import yaml

from hdb_resale.stages.common import RAW, SNAPSHOT, SUMMARY

# Twice the window-to-window spread of the log-space MAE (about 0.001, ADR-0006):
# noise alone shouldn't fail a change
TOLERANCE = 0.002

# What a missing file looks like to DVC: expected where the data isn't (CI)
MISSING = {"deleted", "not in cache"}

# Files that change the model, as opposed to the data it's trained on
MODEL_FILES = ("src/", "params.yaml", "dvc.yaml")


@dataclass(frozen=True)
class Check:
    """One condition of the gate and its result."""

    name: str
    passed: bool
    detail: str
    overridable: bool = False


def stale(status: dict, committed: set[str]) -> list[str]:
    """List the committed files that `dvc status --json` reports as changed.

    Only what is committed counts: on a laptop, the data and the model may be those of
    an experiment, which `dvc pull` or the next run replaces and no PR contains.

    Args:
        status: `dvc status --json` output, by stage or tracked file.
        committed: The files git tracks, relative to the project folder.

    Returns:
        One line per change, e.g. "train: params.yaml (model) modified"; empty when
        dvc.lock matches every committed file.
    """
    changes = []
    for stage, entries in status.items():
        for entry in entries:
            # A plain string: "changed command", "always changed"
            if isinstance(entry, str):
                changes.append(f"{stage}: {entry}")
                continue
            for files in entry.values():
                for path, state in files.items():
                    # Params come as {section: state}
                    if isinstance(state, dict):
                        sections = ", ".join(state)
                        changes.append(f"{stage}: {path} ({sections}) modified")
                    elif path in committed and state not in MISSING:
                        changes.append(f"{stage}: {path} {state}")
    return changes


def other_snapshot(lock: dict, snapshot_md5: str) -> list[str]:
    """Say if the results were made from another data snapshot than the committed one.

    `dvc status` can't tell where the data itself is missing, as in CI.

    Args:
        lock: dvc.lock, parsed.
        snapshot_md5: The committed snapshot's hash, from its DVC pointer file.
    """
    return [
        f"{stage}: {RAW} is another snapshot"
        for stage, recorded in lock["stages"].items()
        for dep in recorded.get("deps", [])
        if dep["path"] == str(RAW) and dep["md5"] != snapshot_md5
    ]


def model_changes(changed_files: list[str]) -> list[str]:
    """Keep the changed files that change the model: its code, params or stages."""
    return [f for f in changed_files if f.startswith(MODEL_FILES)]


def checks(
    candidate: dict,
    reference: dict,
    *,
    stale_changes: list[str],
    data_changed: bool,
    changed_files: list[str],
) -> list[Check]:
    """Run each condition of the gate.

    Args:
        candidate: This change's metrics/summary.json.
        reference: main's metrics/summary.json.
        stale_changes: `stale()` output.
        data_changed: Whether the data snapshot differs from main's.
        changed_files: Files this change touches, relative to the project folder.

    Returns:
        One `Check` per condition, in the order of the module docstring.
    """
    results = [
        Check(
            "fresh",
            not stale_changes,
            "dvc.lock matches"
            if not stale_changes
            else "stale, start the hdb-resale-results workflow on this PR: "
            + "; ".join(stale_changes),
        )
    ]

    candidate_mae = candidate["model"]["validation"]["log_mae"]
    reference_mae = reference["model"]["validation"]["log_mae"]
    if data_changed:
        mixed = model_changes(changed_files)
        results.append(
            Check(
                "one change at once",
                not mixed,
                "data refresh only"
                if not mixed
                else "data refresh mixed with model changes, split into two PRs: "
                + ", ".join(mixed),
            )
        )
        results.append(
            Check(
                "no regression",
                True,
                f"skipped: new data snapshot, scores not comparable "
                f"(validation log_mae {reference_mae:.4f} -> {candidate_mae:.4f})",
            )
        )
    else:
        limit = reference_mae + TOLERANCE
        results.append(
            Check(
                "no regression",
                candidate_mae <= limit,
                f"validation log_mae {candidate_mae:.4f} vs main {reference_mae:.4f}"
                f" (limit {limit:.4f})",
                overridable=True,
            )
        )

    passed = candidate["good_enough"]
    failed = [name for name, ok in passed.items() if name != "all" and not ok]
    results.append(
        Check(
            "good enough",
            passed["all"],
            "test period meets ADR-0006"
            if passed["all"]
            else "test period fails ADR-0006: " + ", ".join(failed),
            overridable=True,
        )
    )
    return results


def verdict(results: list[Check], accepted_reason: str | None = None) -> bool:
    """Whether the change may merge.

    Args:
        results: `checks()` output.
        accepted_reason: Why a regression is accepted, if it is. Overrides failed
            overridable checks only; blank counts as no reason.

    Returns:
        True when every check passed, or every failure is overridable and accepted.
    """
    failures = [check for check in results if not check.passed]
    if accepted_reason and accepted_reason.strip():
        return all(check.overridable for check in failures)
    return not failures


def run(base: str, accepted_reason: str | None) -> None:
    """Gather this change's and the base's files, run the gate, exit 1 if it fails.

    Args:
        base: The git revision to compare with, e.g. origin/main.
        accepted_reason: Why a regression is accepted, if it is.
    """
    results = checks(
        candidate=json.loads(SUMMARY.read_text()),
        reference=json.loads(_run("git", "show", f"{base}:./{SUMMARY}")),
        stale_changes=[
            *stale(
                json.loads(_run("dvc", "status", "--json") or "{}"),
                committed=set(_run("git", "ls-files").splitlines()),
            ),
            *other_snapshot(
                yaml.safe_load(Path("dvc.lock").read_text()),
                _snapshot_md5(SNAPSHOT.read_text()),
            ),
        ],
        data_changed=(
            _snapshot_md5(_run("git", "show", f"{base}:./{SNAPSHOT}"))
            != _snapshot_md5(SNAPSHOT.read_text())
        ),
        # Relative to the project folder, since this change left the base
        changed_files=_run(
            "git", "diff", "--name-only", "--relative", f"{base}...HEAD"
        ).splitlines(),
    )
    for check in results:
        mark = "pass" if check.passed else "FAIL"
        print(f"{mark}  {check.name}: {check.detail}")

    passed = verdict(results, accepted_reason)
    if passed and not all(check.passed for check in results):
        print(f"Accepted: {accepted_reason}")
    print(f"Gate: {'passed' if passed else 'failed'}")
    if not passed:
        raise SystemExit(1)


def _snapshot_md5(pointer: str) -> str:
    """The data snapshot's hash, from its DVC pointer file."""
    return yaml.safe_load(pointer)["outs"][0]["md5"]


def _run(*command: str) -> str:
    """Run a command, fail loudly if it fails, and return what it prints."""
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout
