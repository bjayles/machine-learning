# --- The role the release workflow borrows (.github/workflows/hdb-resale-release.yml):
# download the model and the table of places from the DVC storage, to attach them to a
# release. Read only: nothing in AWS can be changed with it.
resource "aws_iam_role" "release" {
  name                 = "hdb-resale-release"
  permissions_boundary = aws_iam_policy.boundary.arn
  # Only jobs of this repo that run in the `release` GitHub environment, which only the
  # main branch may use
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:${local.repo}:environment:release"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "release" {
  role = aws_iam_role.release.id
  # DVC's storage of the project's files, read only
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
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
    ]
  })
}
