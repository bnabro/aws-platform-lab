# Lets pull requests run `terraform plan` so every change to AWS is visible before it merges.
# The role can look but not touch. Applying stays a deliberate step on a person's machine.
#
# Anyone who can open a pull request from a branch in this repository can run code with this
# role, so it is read-only and kept away from secrets. Pull requests from forks never get it:
# GitHub does not hand them an AWS token.

locals {
  state_bucket = "aws-platform-lab-tfstate-5ba53986" # must match versions.tf
}

data "aws_iam_policy_document" "plan_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [data.aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    # Matched on GitHub's permanent numeric IDs. The names in the claim change when an
    # account or repository is renamed; the IDs never do, and are never reused.
    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:*@${var.github_owner_id}/*@${var.github_repo_id}:pull_request"]
    }
  }
}

data "aws_iam_policy_document" "plan_limits" {
  statement {
    sid    = "NoSecrets"
    effect = "Deny"
    actions = [
      "secretsmanager:GetSecretValue",
      "ssm:GetParameter",
      "ssm:GetParameters",
      "ssm:GetParametersByPath",
      "kms:Decrypt",
      "rds-data:*",
    ]
    resources = ["*"]
  }

  statement {
    sid           = "OnlyTheStateBucket"
    effect        = "Deny"
    actions       = ["s3:GetObject", "s3:GetObjectVersion"]
    not_resources = ["arn:aws:s3:::${local.state_bucket}/*"]
  }
}

resource "aws_iam_role" "plan" {
  name                 = "platform-dev-plan"
  assume_role_policy   = data.aws_iam_policy_document.plan_trust.json
  max_session_duration = 3600
}

resource "aws_iam_role_policy_attachment" "plan_read" {
  role       = aws_iam_role.plan.name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

resource "aws_iam_role_policy" "plan_limits" {
  name   = "plan-limits"
  role   = aws_iam_role.plan.id
  policy = data.aws_iam_policy_document.plan_limits.json
}
