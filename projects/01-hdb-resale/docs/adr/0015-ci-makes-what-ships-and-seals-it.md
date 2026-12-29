# CI makes what ships, and seals it

Laptops experiment; CI makes what ships. The results of a PR that changes the model (`dvc.lock`, the metrics, the stored model) are made by a GitHub Actions workflow, started by hand when the PR is ready, and signed. A PR, a release or a deployment whose `dvc.lock` isn't signed is refused.

This replaces ADR-0008's "CI doesn't rerun the pipeline"; the gate and its four checks are unchanged. ADR-0008 planned the move for when a second person contributes, results depend on the machine, or runs become releases. The last two hold: a Mac and CI's Linux differ around the 6th decimal, enough to change the model's fingerprint, and a merge that changes it publishes a release.

## How it works

1. `hdb-resale-results` is started on a PR, by someone who has read its code. It runs every stage again, whatever `dvc.lock` says.
2. It stores the model, asks GitHub to sign `dvc.lock`, and commits the results to the PR as the project's bot.
3. CI verifies the signature, then the quality gate judges the metrics.
4. The release and deploy workflows verify it again before shipping.

**The seal** is a GitHub artifact attestation: a signed statement that a given workflow of this repo, running from `main`, made the file with this fingerprint. `dvc.lock` holds the fingerprints of the code, the data and every result, so one seal covers them all. There is no key to store or to steal: GitHub signs with the identity of the running workflow.

**Duties are separated**, because the workflow runs code that isn't merged yet:

| | Runs the PR's code | AWS access | Can sign and commit |
|---|---|---|---|
| Run | yes | read the data, log to MLflow | no |
| Publish | no: the PR's files are only read, by `main`'s code | add files to the DVC storage | yes |

The publishing half is a workflow file of its own, because the signature names the file. Code taking over the running half could sign in that workflow's name, which the check refuses.

The monthly refresh and the quarterly upkeep sign their own results: they run `main`'s code.

## The same run gives the same model

GitHub's machines aren't all alike either: two CI runs of the same code gave two fingerprints. The regression is solved by successive approximations, and scikit-learn's default stops them early (tolerance 1e-6), so machines that round the last decimals differently stopped at slightly different answers. The model now uses a tolerance of 1e-13, then rounds its coefficients to 6 decimals. Eight fits on the same sales in a different order, which changes only the rounding, went from estimates up to S$220 apart to the same file, byte for byte. Rounding itself moves an estimate by at most S$4.

## Considered Options

- **Run on every push to a PR.** Nothing to start, but a bot commit after each push, and code run before anyone read it. A small change if starting by hand becomes a burden.
- **Run after the merge.** The simplest PRs, but a worse model would be found once in `main`, and CI would need to write to `main` directly.
- **Trust commits made by the bot.** Shows who committed a file, not how it was made.
- **Rerun in the PR check and compare.** No signature needed, but minutes added to every check, which would need access to the private storage.
- **One job with every permission.** Less to maintain, but a hacked library could replace stored models or sign a result it made up.

## Consequences

- The seal says where a result was made, not that the code is good: that takes a reviewer, and the gate.
- A PR could remove the check from its own copy of CI. The reviewer has to refuse it, and the release workflow, which runs from `main`, checks again.
- An administrator of the repo can still lift these rules, in the open: GitHub's settings and the git history show it.
- Workflows that publish don't reuse CI's download cache, where a PR's code could plant a file.
- When `main` gets new results while a PR is open, the PR's have to be made again.
- Only the bot can create release tags. A release that ships new code with the same model is started from the release workflow, no longer by hand.
