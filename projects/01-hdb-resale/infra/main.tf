# The project's AWS resources. This file: the demo (where its image is stored, what runs
# it, its locked address, its logs, and the role CI borrows to deploy). mlflow.tf: the
# tracking server. retrain.tf: the monthly job's role. results.tf: the roles that make a
# PR's results.
# release.tf: the release workflow's role. Read infra/README.md before applying.

terraform {
  required_version = ">= 1.17"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }

  # What Terraform created, kept in the project's private bucket (repo ADR-0002); the
  # lock file stops two applies from running at once
  backend "s3" {
    bucket       = "bjayles-machine-learning"
    key          = "hdb-resale/terraform/demo.tfstate"
    region       = "ap-southeast-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = "ap-southeast-1"
  # Labels every resource, so the console and the bill show what belongs to the demo
  default_tags {
    tags = { project = "hdb-resale", managed-by = "terraform" }
  }
}

data "aws_caller_identity" "current" {}

locals {
  name   = "hdb-resale-demo"
  bucket = "bjayles-machine-learning" # the repo's data bucket (repo ADR-0002)
  # This repo as GitHub identifies it to AWS: names plus permanent IDs, so that nobody can
  # take over the role by reusing the names. From:
  # gh api repos/bjayles/machine-learning/actions/oidc/customization/sub
  repo = "bjayles@252970723/machine-learning@1354175265"
}

# --- Image repository: where the demo's images are stored, one per release
resource "aws_ecr_repository" "demo" {
  name = local.name
  # A release's image can never be replaced under the same name
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true # checks the image for known security flaws
  }
}

resource "aws_ecr_lifecycle_policy" "demo" {
  repository = aws_ecr_repository.demo.name
  # Older releases are deleted automatically: enough to go back, without paying for all
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the latest 5 images"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 5
      }
      action = { type = "expire" }
    }]
  })
}

# --- Logs: what the server prints, kept 14 days (it holds no inputs, ADR-0010)
resource "aws_cloudwatch_log_group" "demo" {
  name              = "/aws/lambda/${local.name}"
  retention_in_days = 14
}

# --- The function: runs the image when a request arrives
resource "aws_lambda_function" "demo" {
  function_name = local.name
  role          = aws_iam_role.function.arn
  package_type  = "Image"
  image_uri     = "${aws_ecr_repository.demo.repository_url}:${var.first_image}"
  architectures = ["arm64"] # Graviton, like the Mac that builds the image: cheaper too
  memory_size   = 1024      # three times what it uses; more barely shortens a cold start
  timeout       = 30

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.demo.name
  }

  # CI deploys each release by changing the image (.github/workflows/hdb-resale-deploy.yml):
  # Terraform only sets the first one
  lifecycle {
    ignore_changes = [image_uri]
  }
}

# The function's own permissions: writing its logs, nothing else
resource "aws_iam_role" "function" {
  name                 = "${local.name}-function"
  permissions_boundary = aws_iam_policy.boundary.arn
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "function_logs" {
  role = aws_iam_role.function.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = "${aws_cloudwatch_log_group.demo.arn}:*"
    }]
  })
}

# --- Its address, locked: AWS turns away any request not signed by this account
resource "aws_lambda_function_url" "demo" {
  function_name      = aws_lambda_function.demo.function_name
  authorization_type = "AWS_IAM"
}

# --- The role GitHub Actions borrows to deploy, without any stored password (ADR-0002)
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "deploy" {
  name                 = "${local.name}-deploy"
  permissions_boundary = aws_iam_policy.boundary.arn
  # Only this repo's workflows, and only when they run on a release tag
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = { "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com" }
        StringLike   = { "token.actions.githubusercontent.com:sub" = "repo:${local.repo}:ref:refs/tags/hdb-resale_*" }
      }
    }]
  })
}

resource "aws_iam_role_policy" "deploy" {
  role = aws_iam_role.deploy.id
  # Push an image to this one repository, point this one function at it, and call it
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "ecr:GetAuthorizationToken"
        Resource = "*" # an account-wide action: it can't be narrowed
      },
      {
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:BatchGetImage",
          "ecr:CompleteLayerUpload",
          "ecr:DescribeImages",
          "ecr:GetDownloadUrlForLayer",
          "ecr:InitiateLayerUpload",
          "ecr:PutImage",
          "ecr:UploadLayerPart",
        ]
        Resource = aws_ecr_repository.demo.arn
      },
      {
        Effect = "Allow"
        Action = [
          "lambda:GetFunction",
          "lambda:GetFunctionUrlConfig",
          "lambda:InvokeFunction",
          "lambda:InvokeFunctionUrl",
          "lambda:UpdateFunctionCode",
        ]
        Resource = aws_lambda_function.demo.arn
      },
    ]
  })
}
