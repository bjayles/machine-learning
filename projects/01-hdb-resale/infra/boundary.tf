# --- The ceiling of every role in this project (a permissions boundary): whatever a
# role's own policy says, it can never do more than this. The "infra" group may only give
# rights to roles that carry it, and can't change it, so creating a role is no way to
# become an administrator (repo ADR-0003). Only an administrator can apply a change here.
#
# It names resources by pattern: referring to them would be a loop, as they need the roles
# and the roles need the ceiling.
locals {
  account = "ap-southeast-1:${data.aws_caller_identity.current.account_id}"
}

resource "aws_iam_policy" "boundary" {
  name        = "hdb-resale-boundary"
  description = "The most any hdb-resale role can do, whatever its own policy says"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      # Data, models and MLflow's files: read and add, never delete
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
      # Terraform's records describe the roles themselves: out of their reach
      {
        Effect   = "Deny"
        Action   = "s3:*"
        Resource = "arn:aws:s3:::${local.bucket}/hdb-resale/terraform/*"
      },
      {
        Effect   = "Allow"
        Action   = "sagemaker:CallMlflowAppApi"
        Resource = "arn:aws:sagemaker:${local.account}:mlflow-app/*"
      },
      # Deploy the demo, and let it write its logs
      {
        Effect   = "Allow"
        Action   = "ecr:GetAuthorizationToken"
        Resource = "*" # an account-wide action: it can't be narrowed
      },
      {
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:CompleteLayerUpload",
          "ecr:DescribeImages", "ecr:GetDownloadUrlForLayer", "ecr:InitiateLayerUpload",
          "ecr:PutImage", "ecr:UploadLayerPart",
        ]
        Resource = "arn:aws:ecr:${local.account}:repository/hdb-resale-*"
      },
      {
        Effect = "Allow"
        Action = [
          "lambda:GetFunction", "lambda:GetFunctionUrlConfig", "lambda:InvokeFunction",
          "lambda:InvokeFunctionUrl", "lambda:UpdateFunctionCode",
        ]
        Resource = "arn:aws:lambda:${local.account}:function:hdb-resale-*"
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "arn:aws:logs:${local.account}:log-group:/aws/lambda/hdb-resale-*:*"
      },
    ]
  })
}
