# Resale Flat Check: price estimates for HDB resale flats

**Status:** all eight steps are done. Every month, a
scheduled job retrains the model on the new sales and checks how the deployed one
did on them; a release then publishes itself when the model changes. A demo page
and its API return an estimate, a price range and a verdict. Each GitHub release
deploys them to AWS Lambda, with restricted access; they also run on your own
machine ([how](#running-the-demo-and-its-api)). Behind them, the code installs as
a package, one command rebuilds everything from the data snapshot, every run is
logged to MLflow, and on every PR, CI runs the tests, builds the image and blocks
any change that makes the model worse. The model that ships is always made by CI, never
on a laptop, and each person or job only has the access it needs.

**Joining the project?** Start with [CONTRIBUTING](CONTRIBUTING.md). **Something
broke?** See the [runbook](RUNBOOK.md).

**Accuracy:** when it was chosen, the model, a hedonic regression with
block-level location, was within 3.1% of the resale price for half of the test
sales, and within 8.7% for 9 in 10
([residual analysis](notebooks/04-residuals.ipynb)), against 8.6% and 25.7%
for the reference baseline, the median of recent sales of the same town and
flat type ([baselines](notebooks/02-baselines.ipynb)). It is retrained and
tested again on each month's new sales: the latest scores are in
[metrics/summary.json](metrics/summary.json).

An estimator of fair resale prices for Singapore HDB flats, built as a
production-standard ML project: versioned data, a reproducible pipeline,
experiment tracking, tests, CI with a model-quality gate, a live demo, and
monthly retraining.

> Not affiliated with or endorsed by the Housing & Development Board (HDB)
> or any Singapore government agency. Estimates are statistical, not
> valuations, and not financial advice.

![Recording of the demo page. A flat's details are typed in with an asking price of S$330,000: the page answers that it is above the usual range for similar flats, S$279,000 to S$319,000, around an estimate of S$300,000. With S$305,000 instead, it answers that the price is within the usual range.](docs/images/demo.gif)

*The demo running on AWS (release 26.09.1). The block is real, the asking prices
are invented. Access is restricted; it can be shown live on request, or
[run on your own machine](#running-the-demo-and-its-api).*

## Brief

### User and decision

A **buyer sanity-checking a specific listing**: "this 4-room in Tampines is
asking S$650k; is that fair?" The buyer enters what the listing says (block,
street, flat type and model, floor, floor area), and gets back an **estimate**
plus a **price range**. Comparing the asking price to that range gives a
**verdict**: fair, high, or low.

That framing drives the choices below: the buyer judges today's listing from
past sales (so validation must respect time), and thinks in "% above fair
value" (so relative error matters as much as dollars).

### Data

[Resale flat prices based on registration date from Jan-2017 onwards](https://data.gov.sg/datasets/d_8b84c4ee58e3cfc0ece0d773c8ca6abc/view),
published by HDB on data.gov.sg. About 242k resale transactions (Jan 2017
onward), refreshed at least monthly, downloadable in full via the public API
with no key required.

- **2017+ only.** Older datasets (1990-2016) have different schemas and,
  before March 2012, a different date basis. They're added only if the
  backtest shows a need.
- **Registration lag.** Transactions appear when registered, weeks after the
  deal. The current month is always incomplete and is excluded from
  training and evaluation.
- **No coordinates.** Location is town, block, and street only. Block-level
  location captures most of what coordinates would add, so geocoding
  (OneMap) is deferred: only 2% of flats are on a block with no recent sale
  ([residual analysis](notebooks/04-residuals.ipynb), section 3).

### Evaluation

The primary metric is the **log-space MAE**, the average of
|log(estimate / resale price)|: it counts every error and treats 10% too
high like 10% too low. It's read through the median and 90th-percentile %
errors ("half within 3%, 9 in 10 within 9%"), with the MAE in S$ alongside.
A model is **good enough** when its log-space MAE is at most half the
reference baseline's and at most 0.05, 9 in 10 estimates fall within 10%,
and its bias stays within ±1% ([ADR-0006](docs/adr/0006-log-mae-and-good-enough-threshold.md)).
Each estimate comes with a **price range** meant to contain 8 in 10 resale
prices of similar flats, refreshed monthly from the model's latest errors:
currently 6.8% below the estimate to 7.3% above. Its **coverage**, the share of
resale prices that really landed inside, is 79.0% on the test period
([ADR-0009](docs/adr/0009-80-percent-price-range.md)). Estimates that rest on
the street or the town, less precise, get their own range, from their own
errors: currently 7.2% below to 10.3% above, with a coverage of 78.7%
([ADR-0014](docs/adr/0014-street-and-town-estimates-get-their-own-range.md)).

### Validation

A **rolling backtest**: train on the months before month T, test on month
T+1, then move T forward one month and repeat, over 12 monthly test windows.
How many past months each model trains on is one of its settings, chosen on
a separate **validation period** (the 12 months before the test period):
sliding windows won for every model so far (24 months for the current
model).

```
Window 1:  train [2023-10 ... 2025-09]  test 2025-10
Window 2:  train [2023-11 ... 2025-10]  test 2025-11
...
Window 12: train [2024-09 ... 2026-08]  test 2026-09
```

Repeating gives 12 scores instead of one: their average is more reliable
than a single noisy month, and their spread and trend show whether
performance is stable or drifting. This mirrors production, where the model
is retrained monthly and used on the following month. See
[ADR-0001](docs/adr/0001-rolling-backtest.md).

## How the model was reached

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 500}}}%%
flowchart TD
    eda["<b>Exploration</b>: model the log price; prices rose ~50% in 2020–2025<br/>location, size and remaining lease drive price"]
    base["<b>Reference baseline</b>: median of the last 6 months' sales<br/>of the same town and flat type: median error 8.6%"]
    perm2["<b>Baseline per m²</b>: group's price per m² × floor area<br/>dropped (8.9%): a 10% larger flat sells for only ~2% more"]
    first["<b>First model</b>: hedonic regression<br/>town-level location, 12 months: median error 5.3%"]
    line["<b>Lease as a straight line</b>: the same % price change for every year left<br/>dropped: the discount steepens below 60 years left"]
    resid["<b>Residual analysis</b><br/>most errors: price gaps between streets and buildings of a town"]
    geo["<b>Geocoding</b>: exact coordinates from OneMap<br/>deferred: the block already locates 98% of flats"]
    tree["<b>Tree model</b>: learns interactions (e.g. lease × town)<br/>deferred: the residuals show none left"]
    final["<b>Chosen model</b>: block-level location, 24 months<br/>median error 3.1%, good enough"]

    eda --> base
    base -.-> perm2
    base --> first
    first -.-> line
    first --> resid
    resid -.-> geo & tree
    resid --> final

    classDef dropped stroke-dasharray: 5 5
    class perm2,line,geo,tree dropped
```

Solid boxes: the path kept, each step scored on the test period (median %
error, against the resale price). Dashed boxes: the options not kept, and
why: dropped (tried, scored worse) or deferred (not worth it yet, revisited if
the condition changes). Details in the notebooks: [exploration](notebooks/01-eda.ipynb),
[baselines](notebooks/02-baselines.ipynb), [first model](notebooks/03-first-model.ipynb),
[residual analysis](notebooks/04-residuals.ipynb).

## Roadmap

The order in which the project becomes a production system: each step adds
one building block, when a problem calls for it.

| Step | Scope | Problem it solves | Tools and concepts it brought in |
|---|---|---|---|
| 0 | Framing (this brief, ADRs) | Decide the user, the metric and the validation before any code | ADRs, glossary |
| 1 | Ingestion + DVC data versioning | The source is refreshed monthly: every result must trace back to its exact data | data.gov.sg API, DVC, S3, AWS SSO, Ruff, pre-commit hooks |
| 2 | Baseline + time-based validation | A model is only worth its complexity if it clearly beats a simple reference, on months it has never seen | Pandera data contracts, rolling backtest, baselines, hedonic regression (scikit-learn), pytest |
| 3 | DVC pipeline + MLflow tracking | Rerunning steps by hand is error-prone, and runs must stay comparable | `dvc.yaml` stages, `params.yaml`, MLflow |
| 4 | Packaging + tests | The code must install anywhere, and its behaviour be checked automatically | uv package and CLI, smoke test, coverage floor |
| 5 | CI with a model-quality gate | No change merges if a test fails or the model stops being good enough | GitHub Actions, branch protection, quality gate, gitleaks |
| 6 | FastAPI + live demo | A buyer gets an estimate without running any code | FastAPI, Pydantic, Docker, GitHub Releases, AWS Lambda, Terraform, OIDC, Dependabot, CodeQL |
| 7 | Monitoring + monthly retraining | The market moves: detect when the model drifts, and retrain on new months | Scheduled workflow, GitHub App (bot), auto-merge, normal-month check, automatic releases, quarterly upkeep, monitoring record and figures (matplotlib), a price range per location level, yearly review, SageMaker AI serverless MLflow, AWS service quotas |
| 8 | Team readiness | Colleagues can set up, contribute and operate it, with only the access they need | Provenance, signed attestations, separation of duties, least privilege, repeatable training (solver tolerance), IAM Identity Center groups, permissions boundary, CONTRIBUTING, PR template, CODEOWNERS, runbook, failure alerts |

### How the pieces fit together

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 500}}}%%
flowchart LR
    src(["<b>data.gov.sg</b><br/>resale sales, monthly"])
    snap[("<b>Raw snapshot</b><br/>DVC on S3 · step 1")]
    code["<b>hdb_resale package</b><br/>installable · unit + smoke tests · steps 1–4"]
    pipe["<b>Pipeline</b>: dvc repro<br/>contracts, backtest, train<br/>on a laptop: drafts only · steps 2–3, 8"]
    model[("<b>Trained model</b><br/>DVC on S3 · step 3")]
    mlflow[("<b>MLflow runs</b><br/>on AWS, settings, scores, model · steps 3, 7")]
    ci["<b>CI</b> on every PR<br/>lint, tests, quality gate, image check · steps 5–6"]
    api["<b>API</b>: FastAPI<br/>estimate, price range, verdict · step 6"]
    demo["<b>Demo page</b> · step 6"]
    release[("<b>Release</b><br/>code + model, one name<br/>published when the model changes · steps 6–7")]
    image[("<b>Container image</b><br/>Docker: API, page, model · step 6")]
    aws["<b>AWS Lambda</b><br/>runs the image, access restricted · step 6"]
    tf["<b>Terraform</b><br/>describes the AWS resources · step 6"]
    buyer(["<b>Buyer</b><br/>checks a listing"])
    make["<b>Make results</b><br/>CI runs a PR's pipeline, on request · step 8"]
    seal{{"<b>Seal</b> on dvc.lock<br/>signed by GitHub: made in CI · step 8"}}
    job["<b>Monthly refresh</b><br/>scheduled: retrain, PR, merges if normal · step 7"]
    alert["<b>Alert</b><br/>a failed job opens an issue · step 8"]
    mon["<b>Monitoring</b><br/>deployed model vs new sales, figures · step 7"]

    src -- "ingest" --> snap --> pipe
    code --> pipe
    pipe --> model --> mlflow
    code & pipe --> ci
    model & code --> release
    release -- "built by CI" --> image -- "deployed by CI" --> aws --> api
    tf -- "creates" --> aws
    api --> demo -.-> buyer
    src -- "monthly" --> job -- "new snapshot,<br/>dvc repro" --> snap
    job -- "PR" --> ci
    make -- "runs" --> pipe
    make & job -- "sign" --> seal
    seal -- "checked by" --> ci & release
    job -- "scores the deployed model" --> mon
    job & release & image -- "if it fails" --> alert

    classDef todo stroke-dasharray: 5 5
    class buyer todo
```

Solid: what exists today. Dashed: the building blocks and links to come, so
the map grows with the roadmap. The pipeline's inside is in
[Running the pipeline](#running-the-pipeline).

### Key concepts

The ideas behind steps 5 to 8, in plain words, and where this project uses them.

| Concept | What it means | Here |
|---|---|---|
| **Quality gate** | An automatic check that refuses a change if the model gets worse | On every PR that touches the project |
| **Branch and tag rules** | GitHub refuses certain actions, whoever tries | `main` only changes through a checked PR; release tags can't be moved, and only the bot creates them |
| **Infrastructure as code** | Cloud resources are described in files, reviewed like code, and created from them | Terraform, in [infra/](infra/README.md) |
| **OIDC** | A workflow proves who it is to AWS and borrows access for an hour, so there is no password to store or leak | Every workflow that reaches AWS |
| **Least privilege** | Each person or job gets only the access its task needs | Separate AWS roles to retrain, make results, release and deploy |
| **GitHub environment** | A named set of settings and secrets, with rules on who may use it | The jobs that retrain, make results and release: each has its own, for `main` only |
| **Pinning** | Naming the exact version of what we use, by fingerprint, because a version name can be moved to other content | GitHub Actions, base images, `uv.lock` |
| **Bot (GitHub App)** | An account for automation, with its own few permissions and keys that last an hour | Opens the monthly PRs, commits results, publishes releases |
| **Auto-merge** | A PR merges by itself once its checks pass | The monthly refresh, in a normal month only |
| **Drift** | The world moves away from what the model learned, so its errors grow | Followed in [monitoring/](monitoring/README.md), month by month |
| **Fingerprint (hash)** | A short code computed from a file: change one character and it changes | How DVC names files, and how a release knows that the model changed |
| **Serverless** | AWS runs the server and starts it when needed: nothing to maintain, no bill while idle | The demo (Lambda) and MLflow |
| **Service quota** | A limit AWS sets per account, raised on request | The MLflow App: a new account may allow none |
| **Provenance** | Being able to show where a result comes from: which code, which data, which machine | `dvc.lock` records the code and data; the seal adds the machine |
| **Signed attestation (the seal)** | A statement signed by GitHub: this workflow made this exact file. Like a lab's seal on a report | On `dvc.lock`, checked before a merge, a release and a deployment |
| **Groups and permission sets** | People never get rights directly: they join a group (a job in the team), and the group carries the rights | Two groups on AWS, data scientist and infra ([infra/access](../../infra/access/README.md)) |
| **Privilege escalation** | Using a right you have to give yourself more | Creating a role with every right, then borrowing it |
| **Permissions boundary (the ceiling)** | The most a role can ever do, whatever its own rules say; it closes that way up | On every role of the project ([boundary.tf](infra/boundary.tf)) |
| **Separation of duties** | Whoever does the work can't also approve or publish it | The job that runs a PR's code can't publish; the one that publishes never runs it |
| **Solver tolerance** | Some models are solved by getting closer step by step; the tolerance says when to stop. Stop too early and two machines give slightly different answers | 1e-13 in `models.py`, then coefficients rounded to 6 decimals, so that every machine makes the same file |
| **Runbook** | The emergency sheet: from what you see, to how bad it is, to the commands to run | [RUNBOOK.md](RUNBOOK.md) |
| **Alert** | Telling a person who can act that something failed. An automatic job that fails in silence can go unnoticed for weeks | A failed job opens an issue ([workflow](../../.github/workflows/hdb-resale-alert.yml)) |
| **Code owners** | Who is asked to review which files, automatically | [CODEOWNERS](../../.github/CODEOWNERS): access, workflows, and how the model is built |
| **Cache poisoning** | Planting a bad file in a shared cache, for a more trusted job to pick up later | Workflows that publish don't use the shared cache |

### What would change in a company

This is a personal project with one maintainer, so some team settings are left out on
purpose. With a second person:

| | Here | In a company |
|---|---|---|
| **Ownership** | A personal account, with one administrator | A GitHub organisation owns the repo and the bot, with at least two administrators, on AWS too |
| **Approvals** | Automatic checks only: GitHub doesn't let authors approve their own PRs | A code owner approves changes to sensitive files, with at least two owners for each; a normal monthly refresh still merges by itself |
| **Alerts** | A failed automatic job opens an issue assigned to me | Alerts go to a channel the team shares, someone is on duty, and an alarm watches the demo itself |

Moving the repo takes some preparation: the AWS roles and the seal check only accept this
repo under its current name.

### Decisions deferred, and when they're made

| Decision | Step |
|---|---|
| Primary metric and the "good enough" threshold | 2: decided ([ADR-0006](docs/adr/0006-log-mae-and-good-enough-threshold.md)) |
| Geocoding via OneMap (separate terms and account) | 2: deferred, revisit if new blocks become a larger share |
| MLflow hosting | 3: decided ([ADR-0007](docs/adr/0007-mlflow-local-tracking-s3-artifacts.md)), 7: moved to AWS ([ADR-0012](docs/adr/0012-mlflow-on-a-sagemaker-serverless-app.md)) |
| Where the quality gate's metrics come from: committed with the change, not rerun by CI | 5: decided ([ADR-0008](docs/adr/0008-quality-gate-on-committed-metrics.md)), 8: changed, CI makes and signs them ([ADR-0015](docs/adr/0015-ci-makes-what-ships-and-seals-it.md)) |
| Releases: how one name pins the code, the data and the model | 6: decided ([ADR-0011](docs/adr/0011-locked-demo-on-lambda-deployed-by-release.md)), automated at 7 |
| Price range: its level and how it is built | 6: decided ([ADR-0009](docs/adr/0009-80-percent-price-range.md)), 7: its own range for street and town estimates ([ADR-0014](docs/adr/0014-street-and-town-estimates-get-their-own-range.md)) |
| Inputs the API asks for, and what it logs | 6: decided ([ADR-0010](docs/adr/0010-api-looks-up-places-and-stores-no-inputs.md)) |
| Where the demo runs, and who can access it | 6: decided ([ADR-0011](docs/adr/0011-locked-demo-on-lambda-deployed-by-release.md)) |
| Final legal check: the name, the data licence, the notices | 6: done ([below](#name-and-legal-notes)) |
| Keeping the monthly schedule running long term | 7: decided, keeps running, reviewed each December ([below](#running-the-pipeline)) |

## Decisions

- [ADR-0001](docs/adr/0001-rolling-backtest.md): rolling backtest, not random splits
- [ADR-0002](docs/adr/0002-full-raw-snapshots.md): raw data is a full, immutable snapshot
- [ADR-0003](docs/adr/0003-private-dvc-remote.md): the DVC remote is private
- [ADR-0004](docs/adr/0004-pandas-not-polars.md): pandas, not Polars, with Pandera data contracts
- [ADR-0005](docs/adr/0005-month-levels-carried-forward.md): time as month levels, the latest carried forward
- [ADR-0006](docs/adr/0006-log-mae-and-good-enough-threshold.md): log-space MAE as the primary metric, and the "good enough" threshold
- [ADR-0007](docs/adr/0007-mlflow-local-tracking-s3-artifacts.md): MLflow tracking runs locally, artifacts go to S3 (superseded by ADR-0012)
- [ADR-0008](docs/adr/0008-quality-gate-on-committed-metrics.md): the quality gate checks the committed metrics; CI doesn't rerun the pipeline
- [ADR-0009](docs/adr/0009-80-percent-price-range.md): an 80% price range, refreshed monthly from the model's latest errors
- [ADR-0010](docs/adr/0010-api-looks-up-places-and-stores-no-inputs.md): the API looks up what it can, refuses what it can't estimate, and stores no inputs
- [ADR-0011](docs/adr/0011-locked-demo-on-lambda-deployed-by-release.md): the demo runs on AWS Lambda, locked, and each release deploys itself
- [ADR-0012](docs/adr/0012-mlflow-on-a-sagemaker-serverless-app.md): MLflow runs are logged to a serverless MLflow App on AWS
- [ADR-0013](docs/adr/0013-monthly-refresh-merges-itself-when-the-month-is-normal.md): a monthly refresh merges itself when the month looks normal
- [ADR-0014](docs/adr/0014-street-and-town-estimates-get-their-own-range.md): street and town estimates get their own price range
- [ADR-0015](docs/adr/0015-ci-makes-what-ships-and-seals-it.md): CI makes what ships, and seals it

Repo-wide conventions (independent package, shared data bucket) are in the
root [ADR-0001](../../docs/adr/0001-monorepo-conventions.md), and the data
storage setup (S3 in a dedicated workloads account) in root
[ADR-0002](../../docs/adr/0002-s3-in-a-workloads-account.md), and the team's access to
AWS in root [ADR-0003](../../docs/adr/0003-team-access-through-groups.md).

## Getting the data

Run everything from this folder (`projects/01-hdb-resale/`).

**Use the versioned snapshot** (needs access to the private AWS account):

```bash
uv sync                                     # install the project, its tools, MLflow and DVC
aws sso login --profile hdb-data-scientist
uv run dvc remote modify --local storage profile hdb-data-scientist
uv run dvc pull                             # fetch the snapshot and the trained model from S3
```

The `dvc remote modify --local` line is needed once per clone: it tells DVC
which AWS profile to use, in `.dvc/config.local`, which is not committed.

**Or download a new snapshot** from data.gov.sg (no account needed):

```bash
uv run hdb-resale ingest                    # writes data/raw/resale.csv + snapshot.json
uv run dvc add data/raw/resale.csv          # version it, to try it here
```

Ingestion stays outside the pipeline below: its input is the live API, which
changes every month, so the pipeline starts from the versioned snapshot. A new
snapshot changes its hash, and the next `dvc repro` reruns everything after it.
The snapshots behind what ships come from the monthly refresh, which can also be
started by hand.

`data/raw/snapshot.json` records where and when each snapshot came from:
access date, the source's last update, row count, columns, and a sha256
fingerprint of the file.

## Running the pipeline

```bash
aws sso login --profile hdb-data-scientist
export AWS_PROFILE=hdb-data-scientist       # the last stage logs to MLflow, on AWS
export MLFLOW_TRACKING_URI=$(aws sagemaker list-mlflow-apps --query 'Summaries[?Name==`hdb-resale`].Arn' --output text)
uv run dvc repro                            # rerun what changed since the last run: a draft
uv run dvc metrics show                     # the latest scores
uv run dvc dag                              # the stages, in the terminal
uv run pytest                               # the tests
uv run hdb-resale gate                      # CI's quality gate, on the draft
git restore dvc.lock metrics                # drop the draft before committing the code
```

**Making the official results:** a laptop run is a draft; what ships is made by
CI ([ADR-0015](docs/adr/0015-ci-makes-what-ships-and-seals-it.md)). For a PR that
changes the model:

1. Push the code, without `dvc.lock` or the metrics, and open the PR.
2. Read the PR's code, since the next step runs it, then start the workflow
   ([hdb-resale-results](../../.github/workflows/hdb-resale-results.yml)), from the
   Actions tab or with `gh workflow run hdb-resale-results.yml -f pr=<number>`.
3. It reruns every stage, stores the model, seals `dvc.lock` and commits the
   results to the PR as the bot. CI then checks the seal and the quality gate.
4. `git pull` before working on the branch again.

**Tests:** unit tests for each module, and a smoke test that runs every stage
on a tiny snapshot in a throwaway folder (no S3, no network). `uv run pytest`
passes from a fresh clone, with no data or AWS login, and fails if coverage
drops below 90% (a floor against untested code, not a target).

**CI:** every PR and push to main that touches this project runs Ruff (check
mode) and the tests on GitHub Actions
([workflow](../../.github/workflows/hdb-resale.yml)), then, on PRs, the
**quality gate** ([ADR-0008](docs/adr/0008-quality-gate-on-committed-metrics.md)):
the committed metrics must be made by CI (the seal on `dvc.lock`), fresh
(`dvc.lock` matches the code), no worse
than main's on validation (log-space MAE + 0.002), and good enough on test. A
deliberate regression needs the `accept-regression` label, then an
`Accepted regression: <why>` line in the PR description (in that order: editing
the description restarts the check).

**Monthly refresh:** on the 15th of each month, a scheduled workflow
([workflow](../../.github/workflows/hdb-resale-retrain.yml)) downloads a new
snapshot, reruns the pipeline, stores the data and the model, and opens a PR as
the project's bot, a GitHub App that can only write code and PRs to this repo.
CI checks it like any PR. If the newest month looks like the previous ones
(`hdb-resale check-month`: its sales, its error, its coverage, no lost rows), the
PR merges by itself; otherwise it waits for a human, labelled `needs-human`
([ADR-0013](docs/adr/0013-monthly-refresh-merges-itself-when-the-month-is-normal.md)).
It can also be run by hand from the Actions tab.

**Monitoring:** after retraining, the same job scores the model that was
deployed on the months it had never seen (`hdb-resale monitor`): error, bias,
where prices fall against the range, the market's move, and the sales HDB added
to or removed from months already downloaded. Statistics go to
[monitoring/](monitoring/README.md), by month and by location level, flat type
and town; the PR lists the new month. It then redraws two figures. Grey is the
backtest, a model retrained every month; blue is the model actually released.

![Average error per month: backtest and deployed model](monitoring/error.png)

![Share of prices inside the price range per month: backtest and released model](monitoring/coverage.png)

**Quarterly upkeep:** on the 1st of January, April, July and October, a second
bot job ([workflow](../../.github/workflows/hdb-resale-upkeep.yml)) updates every
Python library, reruns the whole pipeline on the same data, and opens a PR that
lists what moved. It never merges itself. Kept apart from the monthly refresh, so a
change in the figures can be traced to the data or to the libraries. Security
fixes don't wait: Dependabot opens them at once.

**How long it runs:** the scheduled jobs keep running, with a review each
December (next: December 2027): what they cost, how often they needed a human,
and whether the demo is still worth keeping live. They stop sooner if they need a
human more than about once a quarter or cost more than about US$5 a month.
Stopping takes `gh workflow disable` for each scheduled workflow; the demo stays
on its last release and the monitoring record keeps its history.

**Protections**, repo-wide: a secret scan on every PR and of the whole history,
CodeQL code scanning, Dependabot alerts and grouped update PRs
([config](../../.github/dependabot.yml)), and release tags that only the
bot can create, and that nobody can move or delete.

**As a package:** `hdb-resale[tracking]` installs everything the pipeline
needs, and `hdb-resale[api]` what the API needs, without MLflow.

```mermaid
flowchart LR
    api(["data.gov.sg<br/>(online)"]) -. "manual download" .-> raw[("raw snapshot")]
    raw --> clean
    clean --> cleaned[("clean table")]
    cleaned --> bbase & bmodel & train
    bbase["backtest-baseline"] --> bpred[("baseline<br/>predictions")]
    bmodel["backtest-model"] --> mpred[("model<br/>predictions")]
    bpred & mpred --> evaluate
    mpred --> prange["price-range"]
    prange --> range[("price range<br/>+ coverage")]
    evaluate --> metrics[("metrics<br/>(scores)")]
    cleaned --> places --> ptable[("streets<br/>and blocks")]
    train["train<br/>(once validated)"] --> model[("trained model")]
    metrics & range & model --> log
    log --> mlflow[("MLflow runs")]
    params[/"params.yaml"/] -.-> bbase & bmodel & prange & train & log
    model ~~~ evaluate
```

Boxes: the stages. Cylinders: the data they read and write. Solid arrows: data
that `dvc repro` passes from stage to stage. Dashed arrows: the manual download,
outside the pipeline, and the settings each stage reads: `train` ships the model
with the settings chosen on the validation scores.

| Stage | What it does |
|---|---|
| `clean` | Types and checks the snapshot (rules from the [EDA notebook](notebooks/01-eda.ipynb), Pandera data contracts in `schemas.py`): any missing value, unknown format or changed column stops the pipeline. |
| `backtest-baseline` | Backtests the reference baseline, the median price of the last 6 months' sales of the same town and flat type, on the validation and test periods. |
| `backtest-model` | Backtests the model on the same windows: a hedonic regression, which explains the log price by the flat's characteristics (location down to the block, floor area, flat type and model, storey, remaining lease) plus a price level per month. |
| `evaluate` | Scores both per backtest window and period ([metrics](#evaluation): log-space MAE, median and 90th-percentile % error, bias), and checks on the test period that the model is ["good enough"](#evaluation): log-space MAE at most half the baseline's and at most 0.05, 9 in 10 estimates within 10%, bias within ±1%. |
| `price-range` | Builds the [price ranges](#evaluation) to ship from the model's errors of the latest 3 months, one for block estimates and one for street and town estimates, and measures their coverage on the test period ([ADR-0009](docs/adr/0009-80-percent-price-range.md), [ADR-0014](docs/adr/0014-street-and-town-estimates-get-their-own-range.md)). |
| `places` | Lists every street and block with a past sale, with its town and lease start year, for the API to look up ([ADR-0010](docs/adr/0010-api-looks-up-places-and-stores-no-inputs.md)). |
| `train` | Fits the model to ship once, on the latest complete months. |
| `log` | Logs the run to MLflow: settings, scores (per period and per backtest window), the price range, the model and the metrics files, and where the run came from (git commit, snapshot hash, and any uncommitted changes as a patch, so every run can be rebuilt). |

Settings are chosen on the **validation period** and reported on the **test
period**: every run scores both, so choosing never looks at the test months.

`dvc.yaml` declares each stage's command, the files it reads and writes, and the
settings it uses from `params.yaml` (chosen in notebooks 02–04 and ADR-0009). `dvc.lock`
records what produced the current outputs (file hashes and settings), and
`dvc repro` reruns only the stages whose inputs changed since, then what
depends on their outputs.

**Where outputs live:** the trained model and the table of places are pushed
to the DVC remote; the other
data outputs are not, since a rerun rebuilds them byte for byte (checked by
their hashes); the metrics are small text files, committed to git so every
change to them shows in a diff.

### Tracking runs with MLflow

`dvc.lock` records how the current outputs were made; MLflow keeps every run,
including those never committed, so runs can be compared side by side. Runs from
this machine and from the monthly refresh go to one MLflow App on AWS, SageMaker
AI's serverless MLflow, and each run's files to S3
([ADR-0012](docs/adr/0012-mlflow-on-a-sagemaker-serverless-app.md)). The `log`
stage refuses to run without `MLFLOW_TRACKING_URI`, the App's address, rather than
fall back to a local file. To browse the runs, signed in as above:

```bash
aws sagemaker create-presigned-mlflow-app-url --arn "$MLFLOW_TRACKING_URI" \
  --query AuthorizedUrl --output text   # a link to the MLflow UI, valid a few minutes
```

then open the link and choose the `hdb-resale` experiment. Each backtest
window's scores are logged as steps 1 to 12 (`window.model.test.log_mae`, etc.),
so the Runs page's chart view plots one curve per run.

The `log` stage writes a receipt, `metrics/mlflow_run.json` (the MLflow run ID),
as a DVC-cached output: returning to settings already run restores that run's
receipt instead of logging a duplicate. The cache is local, so a fresh clone
logs such runs again.

## Running the demo and its API

```bash
uv run hdb-resale serve                     # needs the pipeline's outputs
```

Then open http://127.0.0.1:8000: the demo page, "Resale Flat Check". It is plain
HTML, CSS and JavaScript (`src/hdb_resale/web/`), and only knows the API's
contract, so either side can be replaced without touching the other.

The API is documented at http://127.0.0.1:8000/docs, and can be called directly:

```bash
curl -X POST http://127.0.0.1:8000/estimate -H "Content-Type: application/json" -d '{
  "block": "406", "street": "Ang Mo Kio Ave 10", "flat_type": "2 ROOM",
  "flat_model": "Improved", "floor": 2, "floor_area_sqm": 44, "asking_price": 330000
}'
```

```json
{
  "estimate": 300000,
  "price_range": {"low": 279000, "high": 319000, "share": 0.8},
  "verdict": "high",
  "location_level": "block",
  "model": {"trained_up_to": "2026-09", "data_as_of": "2026-10-13"}
}
```

`high` means above the usual range for similar flats, not overpriced
([ADR-0009](docs/adr/0009-80-percent-price-range.md)). What you enter is not
stored ([ADR-0010](docs/adr/0010-api-looks-up-places-and-stores-no-inputs.md)).

### In a container

The [Dockerfile](Dockerfile) seals the demo, its API and the model in one image,
which runs the same way on any machine, with neither AWS access nor the network:

```bash
docker build -t resale-flat-check .         # needs the pipeline's outputs
docker run --rm -p 8000:8000 resale-flat-check
```

Only what the server needs goes in: no raw data, training tools or credentials
([.dockerignore](.dockerignore) lists what may enter). The server runs under an
account that can't change the files.

On every PR that touches the project, CI builds this image around a tiny model
trained on fake sales, and checks that it starts and answers. To run the same check
locally: `uv run python tests/check_image.py`.

### On AWS

Publishing a [release](https://github.com/bjayles/machine-learning/releases)
deploys it to AWS Lambda: CI builds the image from the release's files, then checks
that it answers. Releases publish themselves: when a merge to main changes the
model, the table of places or the price range, a workflow names the release,
attaches its files and publishes it. Its notes start with what changed since
the previous release, in short and then in detail: the data, the method (the
plain-words `Release note:` line of each PR that changed the code or settings)
and the results, before and after. Terraform describes the AWS resources, and no AWS key is stored
anywhere. Access is restricted, and the demo can be shown live on request
([ADR-0011](docs/adr/0011-locked-demo-on-lambda-deployed-by-release.md),
[setup and commands](infra/README.md)).

## Data licence and attribution

Contains information from *Resale flat prices based on registration date
from Jan-2017 onwards* accessed on 2026-12-26 from data.gov.sg (Housing &
Development Board), which is made available under the terms of the
[Singapore Open Data Licence version 1.0](https://data.gov.sg/open-data-licence).

The [first-model notebook](notebooks/03-first-model.ipynb) also contains
information from *HDB Resale Price Index (1Q2009 = 100), Quarterly* accessed
on 2026-10-25 from data.gov.sg (Housing & Development Board), made available
under the same licence, used to check the model's price index.

The access date is updated with each data snapshot. The code is not
licensed for reuse: all rights reserved (see the repo root `LICENSE`). That
notice covers the code, not the data.

### Name and legal notes

The Housing and Development Act (section 14) reserves the name "HDB" for the
Board: here it only describes the flats, never names the product, which is
"Resale Flat Check". No similar trade mark was found in Singapore's register
(IPOS, December 2026). The demo page carries the licence's attribution notice and
says that the tool is not affiliated with or endorsed by HDB or any government
agency, and is not a valuation.

The licence and data.gov.sg's API terms were re-checked for the monthly refresh
(December 2026): the licence is still version 1.0, and continuing to use the data
accepts any new version, so it is re-checked once a year. The API allows downloads
without a key, at a lower rate, which `ingest` stays under.
