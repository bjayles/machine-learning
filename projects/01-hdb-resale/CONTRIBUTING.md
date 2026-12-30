# Contributing to the HDB resale project

From day one to a model that ships. Read the repo's [guide](../../CONTRIBUTING.md) first,
and the [README](README.md) for what the project does. Run everything from this folder
(`projects/01-hdb-resale/`).

## 1. Get access

| You need | For | Ask the administrator for |
|---|---|---|
| Write access on GitHub | Branches, PRs, starting workflows | An invitation to the repo |
| The `hdb-resale-data-scientist` group on AWS | The data, MLflow, the demo | An account ([how it's added](../../infra/access/README.md#adding-a-person)) |

Without AWS, you can still run everything but MLflow: download the data yourself with
`uv run hdb-resale ingest`, then `uv run dvc repro evaluate price-range places train`. The
data may be newer than the project's, so scores can differ a little.

## 2. Set up, once

With the profile `hdb-data-scientist` in `~/.aws/config` ([what to
write](../../infra/access/README.md#adding-a-person)) and the [AWS
CLI](https://aws.amazon.com/cli/):

```bash
uv sync
aws sso login --profile hdb-data-scientist
uv run dvc remote modify --local storage profile hdb-data-scientist
uv run dvc pull data/raw/resale.csv models/model.pkl models/places.json
uv run pytest                  # everything should pass
```

## 3. Change the model

You can change anything: features, settings, tests, the API. Your code goes through
GitHub, and CI turns it into the model that ships.

| You want to | How |
|---|---|
| Try a setting | Edit `params.yaml`, `uv run dvc repro`, `uv run dvc metrics diff` |
| Try an idea | A notebook in `notebooks/`, or the code in `src/hdb_resale/` |
| Compare runs | MLflow, where every `dvc repro` logs its scores ([how](README.md#tracking-runs-with-mlflow)) |
| Know if it would pass | `uv run hdb-resale gate` |

`dvc repro` needs `AWS_PROFILE` and `MLFLOW_TRACKING_URI` ([both
lines](README.md#running-the-pipeline)).

**Your results are drafts.** Drop them before committing:

```bash
git restore dvc.lock metrics data/raw
```

## 4. Make it official

1. Commit the code and open the PR. In its description, replace the "Release note" line by
   one plain sentence. The `hdb-resale` check fails for now: CI hasn't made the results.
2. Have the code read by someone, then start CI's run. It takes about 5 minutes:

   ```bash
   gh workflow run hdb-resale-results.yml -f pr=<number>
   ```

3. The bot commits the results and the checks run again. `git pull` before going on.
4. Merge. If the model changed, a release publishes itself and goes live in the demo.

**The check still fails?**

| It says | Do |
|---|---|
| `no valid seal` | The results weren't made by CI, or `main` brought new ones: start the workflow again |
| `stale` | The code changed since: start the workflow again |
| `no regression` | The model got worse. If it's a deliberate choice, add the `accept-regression` label, *then* a line `Accepted regression: <why>` to the description |
| `one change at once` | New data and a model change in the same PR: split it |

## What you can't do, and why

| You can't | Because | Instead |
|---|---|---|
| Put a model in the storage or the demo | What ships must be traceable to reviewed code | "Make results", above |
| Add a data source to the storage | Its licence and quality are checked first | Explore it on your machine, then open an issue: an administrator adds it |
| Create a release tag | A release always comes from CI | Merge: it's automatic. New code with the same model: `gh workflow run hdb-resale-release.yml -f always=true` |
| Change AWS resources | They belong to the `hdb-resale-infra` group | Propose the change in `infra/`, in a PR |

## When something breaks

See the [runbook](RUNBOOK.md).
