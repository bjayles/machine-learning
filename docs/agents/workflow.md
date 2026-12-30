# Workflow

How changes reach `main`, and which credentials to use.

## Branches and PRs

People follow `CONTRIBUTING.md` (root, then the project's); this file adds what an agent needs. Keep both, and a project's `RUNBOOK.md`, true when a workflow changes.

Every change lives on its own branch and reaches `main` through a PR that Bertrand reviews and merges himself. Commit in small, self-contained steps on that branch; the `no-commit-to-branch` hook refuses commits made on `main`.

A PR that changes a project's pipeline code (the `src/` files its `dvc.yaml` stages depend on), `params.yaml`, `dvc.yaml` or its `uv.lock` ends its description with one plain-words line: `Release note: <what changes for someone using the estimates>`. The next release's notes list it under Method; without it, they fall back to the PR title. Write it for a reader who doesn't read code: the change and its effect, no file or function names.

## Results are made by CI

A PR that changes what a project ships never carries results made on a laptop (HDB: project ADR-0015). Run `dvc repro` locally to explore, leave `dvc.lock` and `metrics/` out of the commit (`git restore dvc.lock metrics`), then, once the PR's code is reviewed, start `gh workflow run hdb-resale-results.yml -f pr=<number>`: the bot commits the official results to the PR. Pull before working on it again.

## Project README: concepts

A PR that brings in a new tool or idea adds it to the README's "Key concepts" table: what it means in one plain sentence, and where the project uses it.

## Project README diagrams

Each project README keeps its Mermaid diagrams (for HDB: the system map, how the model was reached, the pipeline) up to date: when a step or PR changes what a diagram shows, update the diagram in the same PR. Check the pipeline diagram against `uv run dvc dag`. Take every number from a notebook or an ADR.

## Pre-commit hooks

Every commit runs the hooks in `.pre-commit-config.yaml` (Ruff for each project, secret scanning, large-file and syntax checks). After a fresh clone, enable them with `pre-commit install` (see the root `README.md`, Setup).

When a hook modifies files (Ruff fixes, formatting, whitespace), the commit stops on purpose: review the diff, `git add` the fixed files, and commit again. A hook that fails without fixing anything points at a real problem: fix the cause and keep every commit going through the hooks (no `--no-verify`).

The Ruff hooks check the whole project folder, not just the staged files. When splitting work into several commits, a file left out of a commit can still fail its hook: commit the config change that file depends on first, or set the file aside until its own commit.

## CI

GitHub Actions runs on every PR and push to `main`: `repo-checks.yml` (the repo-wide pre-commit hooks and a gitleaks scan of the history) and one workflow per project (Ruff in check mode, then the tests). CI checks and never fixes. Branch protection on `main` requires these checks to pass.

A project workflow triggers on every PR and filters by path in its first step, not under `on:`: a workflow that never starts leaves its required check waiting and blocks unrelated PRs. Copy `hdb-resale.yml` for a new project, naming its job after the project (branch protection requires checks by job name, so names must be unique), and add that check to the `main` ruleset. Pin actions by commit SHA, with the version in a comment.

## Project commands

Each project is independent (repo ADR-0001): run its commands from its folder (`projects/<project>/`), or from the root with `uv run --directory projects/<project> ...`.

## AWS profiles

Sign in with `aws sso login --profile <profile>`; credentials are short-lived and no long-lived access keys exist (repo ADR-0002).

- `hdb-data-scientist`: daily work on HDB (data, DVC, MLflow, the demo). The default choice there.
- `hdb-infra`: HDB's Terraform and logs.
- `bjayles-workloads-admin`: only what neither can do (e.g. HDB's `boundary.tf`, adding a data source).
- `bjayles-admin`: management account, for account administration only (Organizations, IAM Identity Center, billing). `infra/access/` (the team's groups and rights, repo ADR-0003) is applied with it, by Bertrand only.

Every new role of a project carries its permissions boundary (HDB: `infra/boundary.tf`). When a group's rights change, run `infra/access/check_rights.py` and read it before applying.
