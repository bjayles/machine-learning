# --- The two roles of the "make results" workflow (.github/workflows/hdb-resale-results.yml,
# project ADR-0015). Duties are separated: the job that runs a PR's code can't publish,
# and the job that publishes never runs that code.

locals {
  # Each role is for one GitHub environment, which only the main branch may use
  results_roles = {
    # Runs the PR's code: read the data, log the run
    run = [
      {
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "arn:aws:s3:::${local.bucket}/hdb-resale/files/*"
      },
      {
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = "arn:aws:s3:::${local.bucket}"
        Condition = { StringLike = { "s3:prefix" = ["hdb-resale/files", "hdb-resale/files/*"] } }
      },
      {
        Effect   = "Allow"
        Action   = "sagemaker:CallMlflowAppApi"
        Resource = aws_sagemaker_mlflow_app.tracking.arn
      },
      # The runs' own files (the model, the metrics), which MLflow's client sends to S3
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = "arn:aws:s3:::${local.bucket}/hdb-resale/mlflow/*"
      },
    ]
    # Publishes: add files to the DVC storage, nothing else, not even read them
    publish = [
      {
        Effect   = "Allow"
        Action   = "s3:PutObject"
        Resource = "arn:aws:s3:::${local.bucket}/hdb-resale/files/md5/*"
      },
    ]
  }
}

resource "aws_iam_role" "results" {
  for_each             = local.results_roles
  name                 = "hdb-resale-results-${each.key}"
  permissions_boundary = aws_iam_policy.boundary.arn
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:${local.repo}:environment:results-${each.key}"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "results" {
  for_each = local.results_roles
  role     = aws_iam_role.results[each.key].id
  policy   = jsonencode({ Version = "2012-10-17", Statement = each.value })
}
