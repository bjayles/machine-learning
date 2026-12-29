"""Command-line entry point: the `hdb-resale` command you type in the terminal.

`pyproject.toml` ([project.scripts]) maps the `hdb-resale` command to `main()` below,
so `uv run hdb-resale <subcommand>` ends up here. This file only routes: it reads
what was typed (which subcommand, which options) and calls the matching function
elsewhere. Each pipeline stage's own work lives in `stages/`, which is what dvc.yaml
tracks, so editing this file never makes DVC rerun the pipeline.

Subcommands (all but `ingest`, `gate`, `check-month`, `monitor`, `release`, `place-results` and `serve` are pipeline stages, run by `dvc repro`, see dvc.yaml):
    ingest             Download a full snapshot of the resale dataset (see ingest.py).
    clean              Clean the raw snapshot into data/interim (see stages/clean.py).
    backtest-baseline  Backtest the reference baseline on both periods.
    backtest-model     Backtest the model on both periods.
    evaluate           Score both backtests and check the good-enough threshold.
    price-range        Build the price range to ship and measure its coverage.
    places             List the streets and blocks the API looks up.
    train              Fit the model to ship on the latest complete months.
    log                Log the run to MLflow and write its receipt.
    serve              Run the estimation API on this machine (see api.py).
    gate               Check this change's committed metrics against main's (see gate.py).
    check-month        Check that a monthly refresh looks normal (see normal_month.py).
    monitor            Score the deployed model on the new months, redraw the figures (see monitoring.py).
    release            Name and describe the release this commit makes, if any (see release.py).
    place-results      Sort the results CI made for a PR: git or storage (see results.py).

Settings (the model's, the baseline's, the backtest's, the range's) come from params.yaml.

Run `uv run hdb-resale --help` (or `... ingest --help`) to list them and their options.
"""

import argparse
from pathlib import Path

from hdb_resale import gate, monitoring, normal_month, release, results
from hdb_resale.ingest import ingest
from hdb_resale.stages import (
    backtest_baseline,
    backtest_model,
    clean,
    evaluate,
    log,
    places,
    price_range,
    train,
)
from hdb_resale.stages.common import CLEANED, RAW

# Stages whose only option is the settings file, and the module that runs each
STAGES = {
    "backtest-baseline": (
        backtest_baseline,
        "Backtest the reference baseline on both periods.",
    ),
    "backtest-model": (backtest_model, "Backtest the model on both periods."),
    "price-range": (
        price_range,
        "Build the price range to ship and measure its coverage.",
    ),
    "train": (train, "Fit the model to ship on the latest complete months."),
    "log": (log, "Log the run to MLflow and write its receipt."),
}


def main() -> None:
    """Parse the subcommand and its options, then run the matching function."""
    parser = argparse.ArgumentParser(
        prog="hdb-resale",
        description="Resale Flat Check: price estimates for HDB resale flats.",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    # hdb-resale ingest
    ingest_parser = subcommands.add_parser(
        "ingest", help="Download a full snapshot of the resale dataset."
    )
    ingest_parser.add_argument(
        "--out-dir",
        type=Path,
        default=RAW.parent,
        help="Where to write the snapshot (default: data/raw, relative to where you run the command).",
    )

    # hdb-resale clean
    clean_parser = subcommands.add_parser(
        "clean", help="Clean the raw snapshot into a typed table."
    )
    clean_parser.add_argument(
        "--raw",
        type=Path,
        default=RAW,
        help="Raw snapshot to read (default: data/raw/resale.csv).",
    )
    clean_parser.add_argument(
        "--out",
        type=Path,
        default=CLEANED,
        help="Where to write the cleaned table (default: data/interim/resale.parquet).",
    )

    # hdb-resale evaluate: reads the backtests only, no settings
    subcommands.add_parser(
        "evaluate", help="Score both backtests and check the good-enough threshold."
    )

    # hdb-resale places: reads the cleaned table only, no settings
    subcommands.add_parser(
        "places", help="List the streets and blocks the API looks up."
    )

    # The other stages: fixed paths (dvc.yaml lists them), settings from params.yaml
    for name, (_, help_text) in STAGES.items():
        stage_parser = subcommands.add_parser(name, help=help_text)
        stage_parser.add_argument(
            "--params",
            type=Path,
            default=Path("params.yaml"),
            help="Settings file (default: params.yaml).",
        )

    # hdb-resale serve: not a stage, it runs until stopped
    serve_parser = subcommands.add_parser(
        "serve", help="Run the estimation API on this machine."
    )
    serve_parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Address to listen on (default: 127.0.0.1, this machine only).",
    )
    serve_parser.add_argument(
        "--port", type=int, default=8000, help="Port to listen on (default: 8000)."
    )

    # hdb-resale gate: not a stage, it judges the stages' committed outputs
    gate_parser = subcommands.add_parser(
        "gate", help="Check this change's committed metrics against main's."
    )
    gate_parser.add_argument(
        "--base",
        default="origin/main",
        help="The git revision to compare with (default: origin/main).",
    )
    gate_parser.add_argument(
        "--accept-regression",
        metavar="REASON",
        help="Accept a regression or a model below the threshold, saying why.",
    )

    # hdb-resale check-month: may a monthly refresh merge by itself?
    month_parser = subcommands.add_parser(
        "check-month", help="Check that a monthly refresh looks normal."
    )
    month_parser.add_argument(
        "--base",
        default="origin/main",
        help="The git revision holding the previous snapshot (default: origin/main).",
    )

    # hdb-resale monitor: how did the deployed model do on the months after it?
    monitor_parser = subcommands.add_parser(
        "monitor",
        help="Score the deployed model on the new months and redraw the figures.",
    )
    monitor_parser.add_argument(
        "--base",
        default="origin/main",
        help="The git revision holding the deployed model (default: origin/main).",
    )

    # hdb-resale release: does this commit ship a new model, and under which name?
    release_parser = subcommands.add_parser(
        "release", help="Name and describe the release this commit makes, if any."
    )
    release_parser.add_argument(
        "--base",
        default="HEAD~1",
        help="The commit to compare the shipped files with (default: HEAD~1).",
    )
    release_parser.add_argument(
        "--notes",
        type=Path,
        default=Path("release-notes.md"),
        help="Where to write the release notes (default: release-notes.md).",
    )
    release_parser.add_argument(
        "--always",
        action="store_true",
        help="Make a release even if the model didn't change, to ship new code.",
    )

    # hdb-resale place-results: the publishing half of the "make results" workflow
    results_parser = subcommands.add_parser(
        "place-results", help="Sort the results CI made for a PR: git or storage."
    )
    results_parser.add_argument(
        "--results", type=Path, required=True, help="The folder the run filled."
    )
    results_parser.add_argument(
        "--project", type=Path, required=True, help="The PR's project folder."
    )
    results_parser.add_argument(
        "--store", type=Path, required=True, help="Where to lay out what DVC stores."
    )

    args = parser.parse_args()

    # The commands that aren't pipeline stages, each with its own options
    commands = {
        "ingest": lambda: _ingest(args.out_dir),
        "clean": lambda: clean.run(args.raw, args.out),
        "evaluate": evaluate.run,
        "places": places.run,
        "serve": lambda: _serve(args.host, args.port),
        "gate": lambda: gate.run(args.base, args.accept_regression),
        "check-month": lambda: normal_month.run(args.base),
        "monitor": lambda: monitoring.run(args.base),
        "release": lambda: release.run(args.base, args.notes, always=args.always),
        "place-results": lambda: results.run(args.results, args.project, args.store),
    }
    if args.command in commands:
        commands[args.command]()
    else:
        stage, _ = STAGES[args.command]
        stage.run(args.params)


def _ingest(out_dir: Path) -> None:
    """Download a snapshot and say where it went."""
    metadata = ingest(out_dir)
    print(f"Saved {metadata['rows']:,} rows to {out_dir / metadata['file']}")


def _serve(host: str, port: int) -> None:
    """Start the API, whose web libraries are an optional dependency."""
    try:
        from hdb_resale.api import serve
    except ModuleNotFoundError as missing:
        raise SystemExit(
            f"`hdb-resale serve` needs the api extra ({missing.name} is missing):"
            " install hdb-resale[api]"
        ) from missing
    serve(host, port)
