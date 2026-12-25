# A monthly refresh merges itself when the month looks normal

Once a month, a scheduled GitHub Actions workflow downloads a new snapshot, reruns the pipeline (logging to the MLflow App, ADR-0012), stores the data and the model, and opens a PR: a **monthly refresh**. CI runs the tests and the quality gate on it, as on any PR (ADR-0008). If the gate passes and the month is **normal**, the PR merges by itself; otherwise it waits for a human, with a label. No manual step in a routine month, and a human for the surprises: the gate skips its regression check on new data, and a model can get worse while staying good enough.

## The normal-month rules

`hdb-resale check-month` (`src/hdb_resale/normal_month.py`) looks at the newest test month, the only new information:

| Rule | Normal when | First year (Oct 2025 to Sep 2026) |
|---|---|---|
| Data volume | Its sales are within 50% to 150% of the median of the 12 months before | 1,338 to 2,648 a month |
| Nothing lost | The snapshot has at least as many rows as main's | |
| Error | Its log-space MAE is at most 0.05 (ADR-0006), and at most 0.005 above the month before | 0.0383 to 0.0442; largest jump 0.0016 |
| Coverage | Its price-range coverage is within 75% to 85% | 77.9% to 80.6% |

Each threshold is a little wider than anything seen in the first year, and the check leans towards stopping: a false alarm costs one click, a missed problem puts a worse model live.

## Considered Options

- **Always merge when the gate passes.** No manual step at all, but the only safety net is a fixed bar.
- **Always wait for a human.** Every change is seen, but a monthly manual step is what this automation removes.
- **Opening the PR with GitHub's built-in token.** Free of any secret, but GitHub doesn't start other workflows for what that token does, so CI and the gate would never run on the PR. The PR is opened by a GitHub App installed on this repo only, which can write code and PRs, nothing more, through tokens that last an hour.

## Consequences

- A slow drift passes every month, each month being close to the one before: the test error rose from 3.9% to 4.4% over the first year. Spotting trends is monitoring's job.
- The App's private key and the AWS role the job borrows are restricted to one GitHub environment, `monthly-retrain`, which only the main branch can use.
