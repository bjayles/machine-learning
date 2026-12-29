# The rights of the HDB resale project's two groups. Everything not listed is refused.

locals {
  region  = "ap-southeast-1"
  storage = "arn:aws:s3:::bjayles-machine-learning"
  # The project's resources all have names starting with hdb-resale
  function  = "arn:aws:lambda:${local.region}:${local.workloads}:function:hdb-resale-*"
  images    = "arn:aws:ecr:${local.region}:${local.workloads}:repository/hdb-resale-*"
  logs      = "arn:aws:logs:${local.region}:${local.workloads}:log-group:/aws/lambda/hdb-resale-*"
  mlflow    = "arn:aws:sagemaker:${local.region}:${local.workloads}:mlflow-app/*"
  roles     = "arn:aws:iam::${local.workloads}:role/hdb-resale-*"
  ceiling   = "arn:aws:iam::${local.workloads}:policy/hdb-resale-boundary"
  github_id = "arn:aws:iam::${local.workloads}:oidc-provider/token.actions.githubusercontent.com"

  # Develop the model. The code goes through GitHub, and CI makes and stores what ships
  # (project ADR-0015): no right to write to the model storage
  hdb_resale_data_scientist = [
    {
      Sid      = "ReadDataAndModels"
      Effect   = "Allow"
      Action   = "s3:GetObject"
      Resource = "${local.storage}/hdb-resale/files/*"
    },
    {
      Sid       = "ListThem"
      Effect    = "Allow"
      Action    = "s3:ListBucket"
      Resource  = local.storage
      Condition = { StringLike = { "s3:prefix" = ["hdb-resale/files", "hdb-resale/files/*", "hdb-resale/mlflow/*"] } }
    },
    {
      Sid      = "LogAndBrowseRuns"
      Effect   = "Allow"
      Action   = ["sagemaker:CallMlflowAppApi", "sagemaker:CreatePresignedMlflowAppUrl"]
      Resource = local.mlflow
    },
    {
      Sid      = "RunsFiles"
      Effect   = "Allow"
      Action   = ["s3:GetObject", "s3:PutObject"]
      Resource = "${local.storage}/hdb-resale/mlflow/*"
    },
    {
      Sid      = "FindTheMlflowApp"
      Effect   = "Allow"
      Action   = "sagemaker:ListMlflowApps"
      Resource = "*" # a list: it can't be narrowed
    },
    {
      Sid      = "OpenTheDemo"
      Effect   = "Allow"
      Action   = ["lambda:GetFunctionUrlConfig", "lambda:InvokeFunctionUrl", "lambda:InvokeFunction"]
      Resource = local.function
    },
  ]

  # Run Terraform on the project's resources, and read its logs. Deploying is CI's job:
  # no right to upload an image, change the function's code or write to the model storage
  hdb_resale_infra = [
    {
      Sid      = "TerraformsRecords"
      Effect   = "Allow"
      Action   = ["s3:GetObject", "s3:PutObject"]
      Resource = "${local.storage}/hdb-resale/terraform/*"
    },
    {
      Sid      = "ReleaseTerraformsLock"
      Effect   = "Allow"
      Action   = "s3:DeleteObject"
      Resource = "${local.storage}/hdb-resale/terraform/*.tflock"
    },
    {
      Sid       = "ListThem"
      Effect    = "Allow"
      Action    = "s3:ListBucket"
      Resource  = local.storage
      Condition = { StringLike = { "s3:prefix" = ["hdb-resale/terraform/*"] } }
    },
    {
      Sid    = "ImageRepository"
      Effect = "Allow"
      Action = [
        "ecr:CreateRepository", "ecr:DeleteRepository", "ecr:Describe*", "ecr:Get*",
        "ecr:List*", "ecr:BatchGetImage", "ecr:PutImageScanningConfiguration",
        "ecr:PutImageTagMutability", "ecr:PutLifecyclePolicy", "ecr:DeleteLifecyclePolicy",
        "ecr:SetRepositoryPolicy", "ecr:TagResource", "ecr:UntagResource",
      ]
      Resource = local.images
    },
    {
      Sid    = "Function"
      Effect = "Allow"
      Action = [
        "lambda:CreateFunction", "lambda:DeleteFunction", "lambda:Get*", "lambda:List*",
        "lambda:UpdateFunctionConfiguration", "lambda:CreateFunctionUrlConfig",
        "lambda:UpdateFunctionUrlConfig", "lambda:DeleteFunctionUrlConfig",
        "lambda:TagResource", "lambda:UntagResource",
        "lambda:InvokeFunctionUrl", "lambda:InvokeFunction",
      ]
      Resource = local.function
    },
    {
      Sid    = "Logs"
      Effect = "Allow"
      Action = [
        "logs:CreateLogGroup", "logs:DeleteLogGroup", "logs:PutRetentionPolicy",
        "logs:DeleteRetentionPolicy", "logs:TagResource", "logs:UntagResource",
        "logs:ListTagsForResource", "logs:DescribeLogStreams", "logs:GetLogEvents",
        "logs:FilterLogEvents",
      ]
      Resource = local.logs
    },
    {
      Sid    = "Mlflow"
      Effect = "Allow"
      Action = [
        "sagemaker:CreateMlflowApp", "sagemaker:UpdateMlflowApp", "sagemaker:DeleteMlflowApp",
        "sagemaker:DescribeMlflowApp", "sagemaker:AddTags", "sagemaker:DeleteTags",
        "sagemaker:ListTags",
      ]
      Resource = local.mlflow
    },
    {
      Sid      = "Lists"
      Effect   = "Allow"
      Action   = ["logs:DescribeLogGroups", "sagemaker:ListMlflowApps"]
      Resource = "*" # lists: they can't be narrowed
    },
    {
      Sid    = "ReadRoles"
      Effect = "Allow"
      Action = [
        "iam:GetRole", "iam:GetRolePolicy", "iam:ListRolePolicies",
        "iam:ListAttachedRolePolicies", "iam:ListInstanceProfilesForRole", "iam:ListRoleTags",
        "iam:GetPolicy", "iam:GetPolicyVersion", "iam:ListPolicyVersions", "iam:ListPolicyTags",
        "iam:GetOpenIDConnectProvider",
      ]
      Resource = [local.roles, local.ceiling, local.github_id]
    },
    # Give a role rights only if it carries the ceiling. Without this condition, whoever
    # can create a role can make themselves an administrator
    {
      Sid    = "ChangeRolesUnderTheCeiling"
      Effect = "Allow"
      Action = [
        "iam:CreateRole", "iam:PutRolePolicy", "iam:DeleteRolePolicy",
        "iam:PutRolePermissionsBoundary",
      ]
      Resource  = local.roles
      Condition = { ArnEquals = { "iam:PermissionsBoundary" = local.ceiling } }
    },
    # These can't add rights to a role
    {
      Sid    = "MaintainRoles"
      Effect = "Allow"
      Action = [
        "iam:DeleteRole", "iam:UpdateRole", "iam:UpdateAssumeRolePolicy",
        "iam:TagRole", "iam:UntagRole",
      ]
      Resource = local.roles
    },
    {
      Sid       = "HandRolesToTheServices"
      Effect    = "Allow"
      Action    = "iam:PassRole"
      Resource  = local.roles
      Condition = { StringEquals = { "iam:PassedToService" = ["lambda.amazonaws.com", "sagemaker.amazonaws.com"] } }
    },
    # Already refused above; said outright, so that no later addition opens it by mistake
    {
      Sid    = "NeverTouchTheCeilingOrWhatShips"
      Effect = "Deny"
      Action = [
        "iam:DeleteRolePermissionsBoundary", "iam:CreatePolicyVersion", "iam:DeletePolicy",
        "iam:DeletePolicyVersion", "iam:SetDefaultPolicyVersion",
        "ecr:PutImage", "lambda:UpdateFunctionCode",
      ]
      Resource = "*"
    },
  ]
}
