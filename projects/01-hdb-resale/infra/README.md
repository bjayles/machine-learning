# The demo on AWS

Terraform describes the demo's AWS resources (`main.tf`), in the `bjayles-workloads`
account: an image repository (ECR), the Lambda function that runs the image, its
locked address (function URL, signed requests only), its logs (kept 14 days), and the
role GitHub Actions borrows to deploy, through OIDC. Terraform's record of what it
created is in the project's S3 bucket.

Run everything from this folder, signed in:

```bash
aws sso login --profile bjayles-workloads-admin
export AWS_PROFILE=bjayles-workloads-admin
terraform init                      # once per clone
terraform plan                      # what would change: read it
terraform apply                     # the same plan, then asks for "yes"
```

## Deploying a release

Publishing a GitHub release tagged `hdb-resale_YY.MM.N`, titled `Resale Flat Check YY.MM.N`, deploys it
([workflow](../../../.github/workflows/hdb-resale-deploy.yml)): CI builds the image
from the release's files, pushes it, points the function at it, and checks that it
answers. To go back to an older release, run the workflow by hand on its tag.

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
