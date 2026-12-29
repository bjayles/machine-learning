# --- The role the monthly retraining borrows (.github/workflows/hdb-resale-retrain.yml):
# fetch and store the data and the model (DVC), and log the run (MLflow). Nothing else:
# no deployment, no Terraform state.
resource "aws_iam_role" "retrain" {
  name                 = "hdb-resale-retrain"
  permissions_boundary = aws_iam_policy.boundary.arn
  # Only jobs of this repo that run in the `monthly-retrain` GitHub environment, which
  # only the main branch may use
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:${local.repo}:environment:monthly-retrain"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "retrain" {
  role = aws_iam_role.retrain.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      # The project's data, models and MLflow files: read and add, never delete
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = "arn:aws:s3:::${local.bucket}/hdb-resale/*"
      },
      {
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = "arn:aws:s3:::${local.bucket}"
        Condition = { StringLike = { "s3:prefix" = ["hdb-resale", "hdb-resale/*"] } }
      },
      # Except Terraform's record of the infrastructure, which shares the prefix
      {
        Effect   = "Deny"
        Action   = "s3:*"
        Resource = "arn:aws:s3:::${local.bucket}/hdb-resale/terraform/*"
      },
      # Log runs to the project's MLflow App (sagemaker-mlflow:* is for the older
      # tracking servers, not for Apps)
      {
        Effect   = "Allow"
        Action   = "sagemaker:CallMlflowAppApi"
        Resource = aws_sagemaker_mlflow_app.tracking.arn
      },
    ]
  })
}
