# The demo on AWS

Terraform describes the project's AWS resources, in the `bjayles-workloads` account:

- `main.tf`, the demo: an image repository (ECR), the Lambda function that runs the
  image, its locked address (function URL, signed requests only), its logs (kept 14
  days), and the role GitHub Actions borrows to deploy, through OIDC.
- `boundary.tf`, the ceiling of every role below: the most any of them can do. Only an
  administrator can change it; the rest can be applied by the `hdb-resale-infra` group
  ([who can do what](../../../infra/access/README.md)).
- `mlflow.tf`, the MLflow App that every pipeline run logs to, and the role it uses to
  reach the runs' files in S3 (project ADR-0012).
- `retrain.tf`, the role the monthly refresh borrows, through OIDC: the project's data,
  models and MLflow, nothing else (project ADR-0013).
- `results.tf`, the two roles of the "make results" workflow: one runs a PR's code and
  can only read the data and log to MLflow, the other only adds files to the storage
  (project ADR-0015).
- `release.tf`, the role the release workflow borrows, through OIDC: it can only read
  the files DVC stores (project ADR-0011).

Terraform's record of what it created is in the project's S3 bucket.

Run everything from this folder, signed in with the `hdb-resale-infra` group (a change to
`boundary.tf` needs an administrator):

```bash
aws sso login --profile hdb-infra
export AWS_PROFILE=hdb-infra
terraform init                      # once per clone
terraform plan                      # what would change: read it
terraform apply                     # the same plan, then asks for "yes"
```

## Deploying a release

Publishing a GitHub release tagged `hdb-resale_YY.MM.N`, titled `Resale Flat Check YY.MM.N`, deploys it
([workflow](../../../.github/workflows/hdb-resale-deploy.yml)): CI builds the image
from the release's files, pushes it, points the function at it, and checks that it
answers. To go back to an older release, run the workflow by hand on its tag.

Releases publish themselves
([workflow](../../../.github/workflows/hdb-resale-release.yml)): when a merge to main
changes the fingerprint of the model, the table of places or the price range in
`dvc.lock`, the workflow names the release (`uv run hdb-resale release` does the same
locally), attaches its files from the DVC storage and publishes it as the project's bot.

## Opening the demo

Its address only answers requests signed by this AWS account, which a browser can't
do. A small local server signs them for you:

```bash
uv run python infra/open_demo.py    # from the project folder, signed in as above
```

then open http://127.0.0.1:8001. After a pause, the first page takes about 5 seconds (a
cold start); the very first start of a new image took 24 seconds, and the deployment's
own check absorbs it. Before showing the demo, open it once.

## The first time

The function needs an image to exist before it can be created, so the first setup is
done in three steps:

1. `terraform apply -target=aws_ecr_repository.demo`: the image repository only.
2. Build a first image, named `bootstrap` since it isn't a release, and push it, from
   the project folder:

   ```bash
   REPO=$(terraform -chdir=infra output -raw repository_url)
   aws ecr get-login-password | docker login --username AWS --password-stdin "${REPO%%/*}"
   docker buildx build --platform linux/arm64 --provenance=false --sbom=false \
     --tag "$REPO:bootstrap" --push .
   ```

3. `terraform apply`: everything else. Then give the deploy workflow its role:
   `gh variable set HDB_RESALE_DEPLOY_ROLE --body "$(terraform output -raw deploy_role_arn)"`.

## The MLflow App's quota

A new AWS account may allow 0 MLflow Apps (Service Quotas, SageMaker, "The maximum
number of MLflow Apps that can be created"). Service Quotas only accepts requests above
the default of 3, so raising it from 0 takes a support case (Support Center, "Service
limit increase"). Then give the monthly refresh the App's address:
`gh variable set HDB_RESALE_MLFLOW_URI --env monthly-retrain --body "$(terraform output -raw mlflow_tracking_uri)"`.

## The settings on GitHub

Terraform only describes AWS. On GitHub's side, each job that retrains, makes results or
releases has its own environment, for the `main` branch only (repo Settings,
Environments):

| Environment | Used by | Variables | Secret |
|---|---|---|---|
| `monthly-retrain` | monthly refresh, quarterly upkeep | `HDB_RESALE_RETRAIN_ROLE`, `HDB_RESALE_MLFLOW_URI`, `RESALE_BOT_CLIENT_ID` | the bot's key |
| `results-run` | "make results", the half that runs a PR's code | `HDB_RESALE_RESULTS_RUN_ROLE`, `HDB_RESALE_MLFLOW_URI` | none, on purpose |
| `results-publish` | "make results", the half that publishes | `HDB_RESALE_RESULTS_PUBLISH_ROLE`, `RESALE_BOT_CLIENT_ID` | the bot's key |
| `release` | release workflow | `HDB_RESALE_RELEASE_ROLE`, `RESALE_BOT_CLIENT_ID` | the bot's key |

The roles' addresses come from `terraform output`. The bot's key is a different one in
each environment, so that one can be replaced without touching the others: generate it
in the GitHub App's settings, then, from the folder it was downloaded to:

```bash
gh secret set RESALE_BOT_PRIVATE_KEY --env <environment> < <the key>.pem && rm <the key>.pem
```

Two tag rules (Settings, Rules) protect the releases: nobody can move or delete an
`hdb-resale_*` tag, and only the bot can create one.
