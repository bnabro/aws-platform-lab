# Apps that keep their data on the shared database. Each gets its own database, a login
# role that owns it, and a secret holding that role's password. Apps never see the admin login.
#
# After adding an app here and applying, run "App databases" from the Actions tab (apps/setup.py).

locals {
  apps = {
    brain-on-gain = "brainongain"
  }
}

module "app_database" {
  source   = "../../modules/app-database"
  for_each = local.apps

  app           = each.key
  database      = each.value
  prefix        = "platform-dev/apps"
  recovery_days = 0 # dev should be easy to throw away
}

data "aws_iam_policy_document" "app_setup_trust" {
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

    # Only this repository's main branch, matched on GitHub's permanent numeric IDs.
    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:*@${var.github_owner_id}/*@${var.github_repo_id}:ref:refs/heads/main"]
    }
  }
}

data "aws_iam_policy_document" "app_setup" {
  statement {
    sid       = "FindTheCluster"
    actions   = ["rds:DescribeDBClusters"]
    resources = [module.database.cluster_arn]
  }

  statement {
    sid       = "FindTheApps"
    actions   = ["secretsmanager:ListSecrets"]
    resources = ["*"] # AWS does not allow listing to be narrowed
  }

  statement {
    sid       = "RunSetupSql"
    actions   = ["rds-data:ExecuteStatement"]
    resources = [module.database.cluster_arn]
  }

  statement {
    sid       = "UseTheAdminLogin"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [module.database.secret_arn]
  }

  statement {
    sid       = "LookAfterAppLogins"
    actions   = ["secretsmanager:DescribeSecret", "secretsmanager:GetSecretValue", "secretsmanager:PutSecretValue"]
    resources = [for app in module.app_database : app.secret_arn]
  }
}

resource "aws_iam_role" "app_setup" {
  name                 = "platform-dev-app-setup"
  assume_role_policy   = data.aws_iam_policy_document.app_setup_trust.json
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "app_setup" {
  name   = "app-setup"
  role   = aws_iam_role.app_setup.id
  policy = data.aws_iam_policy_document.app_setup.json
}
