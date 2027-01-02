# Runbook

Something broke? Find what you see, then follow the steps. Nothing here is urgent by
itself: **the demo keeps running on its last release**, whatever happens to a job.

| What you see | Go to |
|---|---|
| An issue "Failed job: ..." | The line below for that job (`hdb-resale` alone: [2](#2-the-month-isnt-normal)) |
| `hdb-resale-retrain` failed | [1](#1-the-monthly-refresh-failed) |
| A PR labelled `needs-human` | [2](#2-the-month-isnt-normal) |
| No refresh came after the 15th | [3](#3-no-refresh-came) |
| `hdb-resale-release` failed, or a merge made no release | [4](#4-the-release-failed) |
| `hdb-resale-deploy` failed | [5](#5-the-deployment-failed) |
| The model that went live is wrong | [6](#6-go-back-to-an-older-release) |
| The demo doesn't answer | [7](#7-the-demo-doesnt-answer) |
| `hdb-resale-results` failed on a PR | [8](#8-make-results-failed) |
| A PR from Dependabot or the upkeep | [9](#9-a-pr-that-updates-libraries) |
| Every job stays `queued` | [10](#10-every-job-stays-queued) |

**You need** write access on GitHub and the GitHub CLI. Entry 7 also needs the
`hdb-resale-infra` group on AWS.

**Read any failure** with:

```bash
gh run list --workflow <name>.yml --limit 5      # find its number
gh run view <number> --log-failed | tail -40     # why it failed
```

**Still stuck after 30 minutes?** Stop, and ask the administrator (@bjayles), with the
run's link and what you tried.

## 1. The monthly refresh failed

**How bad:** not urgent. The model stays a month older until it's fixed; a few days don't
matter.

| The log says | What it is | Do |
|---|---|---|
| `data.gov.sg`, `Timeout`, HTTP 5xx | The source is down | Run it again tomorrow |
| `SchemaError` | HDB changed its file: a new column, or a value never seen | Don't work around it. Open an issue: the cleaning rules need a decision |
| `403`, `AccessDenied` | A role lost a right | See what changed: `git log --oneline -- infra ../../infra`. Ask an administrator |
| `already exists`, `rejected` while pushing | A branch is left from an earlier try | `git push origin --delete monthly-refresh-<date>`, then run it again |
| Anything else in the pipeline | A bug on the new data | Reproduce it: `uv run hdb-resale ingest`, `uv run dvc repro` |

Run it again, at any time:

```bash
gh workflow run hdb-resale-retrain.yml
```

It starts over with fresh data and is safe to repeat: if nothing is new, it stops there.

## 2. The month isn't normal

**How bad:** a decision, not a failure. The new model is ready but waits for you. While its
PR is open, no other refresh starts: decide before the next 15th.

The PR's description says which rule failed ([the rules](docs/adr/0013-monthly-refresh-merges-itself-when-the-month-is-normal.md)):

| Rule | First question |
|---|---|
| Data volume | Holiday month, or a new housing policy? Or is the file incomplete? Compare with the [source](https://data.gov.sg/datasets/d_8b84c4ee58e3cfc0ece0d773c8ca6abc/view) |
| Nothing lost | HDB removed past sales. A few are corrections; many are a problem |
| Error, coverage | One bad month, or a trend? Look at [monitoring/](monitoring/README.md), first by group in `segments.csv` |

- **No label, but its checks fail:** read why. If the gate refused the model, decide as
  below; otherwise `gh run rerun <number> --failed`.
- **It has an explanation, and the model still does its job:** say why in a comment, then
  `gh pr merge <number> --merge`. It releases and deploys by itself.
- **The data looks wrong:** `gh pr close <number> --delete-branch`. Next month starts from
  `main` again, so nothing is lost.
- **The error keeps rising for months:** merge if it's still good enough, and open an issue:
  the model itself needs work.

## 3. No refresh came

**How bad:** not urgent.

```bash
gh run list --workflow hdb-resale-retrain.yml --limit 3
gh pr list --label monthly-refresh                  # one still open blocks the next
gh workflow list --all | grep retrain               # is it disabled?
```

- **It ran and found nothing new:** normal, HDB hadn't updated its file. Run it again in a
  few days.
- **It's disabled:** GitHub stops scheduled jobs after 60 days without activity in the
  repo. `gh workflow enable hdb-resale-retrain.yml`, and the same for
  `hdb-resale-upkeep.yml`.

## 4. The release failed

**How bad:** not urgent. `main` has the new model, the demo still has the previous one.

- **`no valid seal`:** CI didn't make these results. **Don't try to get around it.** Open a
  PR, however small, and start "make results" on it.
- **Anything else:** run it again. It releases whatever changed since the last release:

  ```bash
  gh workflow run hdb-resale-release.yml
  ```

- **It passed, but made no release:** normal if the model, the table of places and the
  price range didn't change. To ship new code alone, add `-f always=true`.

## 5. The deployment failed

**How bad:** check first whether the demo answers ([7](#7-the-demo-doesnt-answer)). If it
does, not urgent: the previous model still serves.

- **Failed before "Point the function at it":** nothing changed. Run it again:
  `gh run rerun <number> --failed`.
- **Failed at "Check that it answers":** the new version is live but doesn't answer as
  expected. Go back to the previous release ([6](#6-go-back-to-an-older-release)), then
  investigate.

## 6. Go back to an older release

**How bad:** do it now, understand later. It takes about 2 minutes.

```bash
gh release list --limit 5                                          # choose one that worked
gh workflow run hdb-resale-deploy.yml --ref hdb-resale_<YY.MM.N>
gh run watch                                                       # choose the run
```

Then stop the next refresh from putting the problem back, and open an issue:

```bash
gh workflow disable hdb-resale-retrain.yml    # enable it again once fixed
```

## 7. The demo doesn't answer

**How bad:** only visible to those with access. Its address refuses strangers on purpose
(`403` in a browser is normal): test it as below.

```bash
aws sso login --profile hdb-infra && export AWS_PROFILE=hdb-infra
uv run python infra/open_demo.py                        # then http://127.0.0.1:8001
aws logs tail /aws/lambda/hdb-resale-demo --since 1h    # what the server says
```

- **The first page takes 5 seconds:** normal after a pause (a cold start).
- **Errors in the logs since a release:** go back to the previous one
  ([6](#6-go-back-to-an-older-release)).
- **`terraform -chdir=infra plan` shows changes nobody asked for:** someone changed
  something by hand. Read them, then `apply` to put things back as described.

## 8. "Make results" failed

**How bad:** it blocks that PR only.

- **The log is empty and a job is missing:** the workflow file itself is wrong. The run's
  page says why.
- **In `run`:** the PR's code fails. Reproduce it with `uv run dvc repro`.
- **In `publish`, "Commit the results":** someone pushed meanwhile, so the results are
  those of older code. Start it again.
- **In `publish`, "Check and sort the results":** a result is missing, or outside `metrics/`
  and `models/`. See `dvc.yaml`.

## 9. A PR that updates libraries

**How bad:** routine, but a new library version can change the model, and DVC can't see it.

- **From the upkeep:** CI already reran everything. Check in its description that the
  scores barely moved, then merge. It makes a release only if the model, the table of places
  or the price range changed; otherwise the demo gets the new libraries at the next release.
- **From Dependabot, touching `projects/01-hdb-resale/uv.lock`:** start "make results" on it
  first (`gh workflow run hdb-resale-results.yml -f pr=<number>`), then the same check.
- **From Dependabot, anything else:** merge once the checks pass.

## 10. Every job stays queued

**How bad:** nothing is broken or lost, but nothing can merge, release or deploy meanwhile.
A few minutes in the queue is normal.

1. Look at [GitHub's status page](https://www.githubstatus.com), at "Actions". An incident
   there, even a slow-down: wait. Starting the jobs again doesn't help, they join the same
   queue. GitHub cancels a job after 24 hours in the queue: start it again then.
2. No incident: open the run's page and look for a message, then ask the administrator to
   check **Settings → Billing** on GitHub (a payment or usage limit also stops jobs).

## After an incident

Add what you learned here, in the same PR as the fix: a new line in a table is enough.
