# MLflow runs are logged to a serverless MLflow App on AWS

Supersedes ADR-0007. Once the monthly retraining runs on GitHub Actions (step 7), the machine that logs a run starts empty and is wiped afterwards, so it can't write to a SQLite file on the laptop. Every run, from the laptop or from CI, is now logged to one **MLflow App**, SageMaker AI's serverless MLflow, in the workloads account (repo ADR-0002), described in Terraform (`infra/mlflow.tf`). The runs' files stay where they were, under `s3://bjayles-machine-learning/hdb-resale/mlflow/`.

AWS charges nothing for the App beyond the S3 storage of the runs' files. Access goes through AWS sign-in: the laptop uses the SSO login, and CI borrows a role through OIDC, so no MLflow password or token exists anywhere. The same `mlflow` library and UI are used as before, with AWS's `sagemaker-mlflow` plugin signing the requests.

## Considered Options

- **The SQLite file kept in S3**, downloaded before each run and uploaded after. Free and familiar, but two writers (the laptop and CI) can overwrite each other's runs: a workaround, not a store.
- **CI doesn't log to MLflow.** The monthly runs would be recorded only by git (`dvc.lock`, the metrics) and the releases, and couldn't be compared with experiments in one place.
- **A self-hosted server, a provisioned SageMaker tracking server, or a free tier** (ADR-0007's options): a server to run, about US$430 a month, or long-lived tokens on a third party's servers.

## Consequences

- `MLFLOW_TRACKING_URI` must be set to the App's ARN (`terraform output -raw mlflow_tracking_uri`): the `log` stage refuses to run without it rather than fall back to a local file, which would split the history again. The ARN is kept out of the repo, which is public.
- New AWS accounts may start with a quota of 0 MLflow Apps: raising it took a support case.
- The runs logged before this decision are in the laptop's `mlflow.db`.
