# --- MLflow: one tracking server that the laptop and the monthly job both log to
# (project ADR-0012). Serverless: AWS runs it, at no charge beyond the S3 storage of the
# runs' files, which stay in the project's bucket.
resource "aws_sagemaker_mlflow_app" "tracking" {
  name               = "hdb-resale"
  role_arn           = aws_iam_role.mlflow.arn
  artifact_store_uri = "s3://${local.bucket}/hdb-resale/mlflow"
  # Runs aren't copied into SageMaker's own model registry: releases name the models
  model_registration_mode = "AutoModelRegistrationDisabled"
}

# The role the MLflow App itself uses: reading and writing the runs' files, nothing else
resource "aws_iam_role" "mlflow" {
  name                 = "hdb-resale-mlflow"
  permissions_boundary = aws_iam_policy.boundary.arn
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "sagemaker.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "mlflow" {
  role = aws_iam_role.mlflow.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = "arn:aws:s3:::${local.bucket}/hdb-resale/mlflow/*"
      },
      {
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = "arn:aws:s3:::${local.bucket}"
        Condition = { StringLike = { "s3:prefix" = "hdb-resale/mlflow/*" } }
      },
    ]
  })
}
