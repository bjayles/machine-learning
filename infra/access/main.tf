# Who can do what on AWS: the team's groups and their rights (repo ADR-0003). It runs on
# the management account, apart from the projects' own Terraform, so that nobody who
# receives access here can change it. Read README.md before applying.

terraform {
  required_version = ">= 1.17"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }

  # In the management account, where the project roles can't read or change it
  backend "s3" {
    bucket       = "bjayles-access-terraform"
    key          = "access.tfstate"
    region       = "ap-southeast-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = "ap-southeast-1"
  default_tags {
    tags = { managed-by = "terraform" }
  }
}

data "aws_ssoadmin_instances" "this" {}
data "aws_organizations_organization" "this" {}

locals {
  instance  = one(data.aws_ssoadmin_instances.this.arns)
  directory = one(data.aws_ssoadmin_instances.this.identity_store_ids)
  # Looked up by name: the account's number stays out of this public repo
  workloads = one([
    for account in data.aws_organizations_organization.this.accounts :
    account.id if account.name == "bjayles-workloads"
  ])

  # One entry per group: its name, what it's for, and its rights (see hdb-resale.tf)
  groups = {
    hdb-resale-data-scientist = {
      description = "Develop the HDB resale model: read the data, log to MLflow"
      policy      = local.hdb_resale_data_scientist
    }
    hdb-resale-infra = {
      description = "Manage the HDB resale AWS resources with Terraform"
      policy      = local.hdb_resale_infra
    }
  }
}

# The groups. Who is in them is set in the console: this repo is public
resource "aws_identitystore_group" "team" {
  for_each          = local.groups
  identity_store_id = local.directory
  display_name      = each.key
  description       = each.value.description
}

# What each group may do: AWS turns this into a role that its members borrow
resource "aws_ssoadmin_permission_set" "team" {
  for_each     = local.groups
  instance_arn = local.instance
  name         = each.key
  description  = each.value.description
}

resource "aws_ssoadmin_permission_set_inline_policy" "team" {
  for_each           = local.groups
  instance_arn       = local.instance
  permission_set_arn = aws_ssoadmin_permission_set.team[each.key].arn
  inline_policy      = jsonencode({ Version = "2012-10-17", Statement = each.value.policy })
}

# Where: in the workloads account only
resource "aws_ssoadmin_account_assignment" "team" {
  for_each           = local.groups
  instance_arn       = local.instance
  permission_set_arn = aws_ssoadmin_permission_set.team[each.key].arn
  principal_type     = "GROUP"
  principal_id       = aws_identitystore_group.team[each.key].group_id
  target_type        = "AWS_ACCOUNT"
  target_id          = local.workloads
}
