# The demo runs on AWS Lambda, locked, and each release deploys itself

The demo runs as a container on **AWS Lambda**, in the workloads account (repo ADR-0002). Its address only answers requests signed by that account. Publishing a **GitHub release** deploys it. The AWS resources are described in **Terraform** (`infra/`).

## Locked, not public

This is a portfolio project, not a service. A public price estimator would bring abuse and cost to guard against, and more legal exposure: the data licence asks its users to cover claims made against the agency because of their application. So AWS refuses strangers before our code runs, the README shows a recording, and the demo can be opened live from the owner's machine (`infra/open_demo.py` signs the browser's requests).

Opening it to everyone would take a change of access settings, plus the guards it doesn't need today: a cap on simultaneous requests and an automatic shut-off on cost.

## A release names the code and the model together

A release is a git tag, `hdb-resale_YY.MM.N`, with the pipeline's outputs attached: the model, the table of places, the price range and the data's date, with their fingerprints. `YY.MM` is the latest month the model learned from, which is the first question about a model retrained monthly; `N` counts the releases made from it. Its title is `Resale Flat Check YY.MM.N`: the Housing and Development Act reserves the name "HDB" for the Board, so it describes the flats but never names the product. The first three releases, titled `HDB resale`, predate this rule.

A release publishes itself (since step 7): when a merge to main changes the fingerprint of a file that ships (the model, the table of places, the price range), a workflow names it, attaches the files from the DVC storage and publishes it as the project's bot, which starts the deployment. A change of code alone makes no release, because the model a buyer gets is the same; one can be started from the workflow to ship new code (its `always` option). Since step 8, only the bot can create a release's tag, and the workflow first checks that CI made the model (ADR-0015). Its notes start with what changed since the previous release: data, method and results, in sentences built from the numbers plus each merged PR's own plain-words `Release note:` line, so nothing is published that wasn't reviewed.

The deployment builds the image from those files, after checking them against their fingerprints and against `dvc.lock`, itself checked to be made by CI (ADR-0015). It needs no access to the data bucket. Each release's image is built once and can't be overwritten; the latest 5 are kept, and running the workflow on an older tag goes back to it.

## No stored credentials

GitHub Actions borrows an AWS role through OIDC, only for this repo and only from a release tag. The role can push to one image repository, update one function and call it. The function itself can only write its logs.

## Considered Options

- **Render, Hugging Face Spaces.** Simpler and free, but Render's free tier takes about a minute to wake up, Hugging Face's free tier looked uncertain, and Hugging Face would need a long-lived token.
- **A server that is always on.** No cold start, but a monthly bill for a demo that is rarely opened.
- **A public link, or a link with an access code.** A visitor could try it alone, at the cost described above. To reconsider if the demo ever needs users.
- **CloudFormation.** No extra tool and no state to store, but AWS only. Terraform applies to any cloud.
- **MLflow Model Registry** to name releases. It needs a shared MLflow server (ADR-0007), while a git tag already pins the code, the data and the model.

## Consequences

- After a pause, the first request takes about 5 seconds (a cold start). More memory barely changes it: measured at 1, 2 and 3 GB. The very first start of a new image took 24 seconds, and the deployment's own check absorbs it.
- Terraform creates the function with a first image pushed by hand, then leaves the image to the deployments.
- The logs are kept 14 days. They hold the server's technical lines (ADR-0010) and Lambda's own timings, no inputs.
- Release `26.09.0` predates the Lambda support in the Dockerfile, so it can't be deployed: the first one that can is `26.09.1`.
- The release workflow borrows its own role, which can only read the DVC storage's files. It publishes with the bot's token because GitHub doesn't start other workflows for its own token.
