# The quality gate checks the committed metrics; CI doesn't rerun the pipeline

> Partly superseded by [ADR-0015](0015-ci-makes-what-ships-and-seals-it.md): the committed metrics are now made and signed by CI. The gate's checks, below, still apply.

Every PR that touches this project runs a model-quality gate in CI (`hdb-resale gate`, `src/hdb_resale/gate.py`). CI has no data and no AWS access, so it doesn't retrain: it judges the `metrics/summary.json` committed with the change, after checking it can trust it. Four checks:

- **Fresh:** `dvc status` finds no change to the code, params, stages or metrics since `dvc.lock`, other than data missing from the CI machine, and the results were made from the committed data snapshot. So the committed metrics come from the committed code, and a change can't skip `dvc repro`.
- **No regression:** the validation log-space MAE (ADR-0006) is at most main's **+ 0.002**, twice its window-to-window spread, so noise alone doesn't fail a change. Validation, not test: the gate chooses, and choosing on the test period would slowly turn it into a validation set.
- **Good enough:** the test period meets the ADR-0006 threshold. A fixed bar, not something to optimise, so checking it on test doesn't leak.
- **One change at once:** when the data snapshot differs from main's, the windows shift and scores stop being comparable: the regression check is skipped, and the change may not also touch the model's code, params or stages. Data refreshes and model changes go in separate PRs.

Regressions are usually accidental, but sometimes chosen (a simpler, explainable model for a small loss). The `accept-regression` label, with an `Accepted regression: <why>` line in the PR description, overrides the regression and threshold checks, so the trade-off is deliberate and recorded next to the change. Stale metrics and mixed changes can't be overridden. Branch protection on `main` requires the check, with no bypass.

## Considered Options

- **CI reruns the pipeline** and scores the change itself. The stronger guarantee: no trust in a laptop run. But CI would need the data (an AWS role assumed via GitHub OIDC, as repo ADR-0002 allows no long-lived keys), MLflow runs it can log to (a shared tracking server, reopening ADR-0007), and minutes of compute per PR, all before anything else uses them.
- **Logic inline in the workflow YAML.** Untested, and runnable only on GitHub. As a subcommand, the gate is unit-tested and gives CI's verdict locally before pushing.

## Consequences

Each stage must depend on exactly the files that can change its result: too broad, and harmless edits fail the freshness check (why each stage has its own entry point in `src/hdb_resale/stages/`).

Move to CI rerunning the pipeline when any of these holds: more than one person contributes (a laptop run becomes a trust assumption), results depend on the machine (non-deterministic or GPU training), or runs become official releases or scheduled retraining (steps 6–7, which need CI to reach the data and an MLflow server anyway).
