# Permissions and alarm for the scheduled restore drill (see /drill).

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

# Created by the brain-on-gain repository. An account can only have one.
data "aws_iam_openid_connect_provider" "github" {
  url = "https://token.actions.githubusercontent.com"
}

locals {
  rds    = "arn:aws:rds:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}"
  source = module.database.cluster_arn

  # Everything the drill creates starts with this. The real database does not match it.
  copy          = "${module.database.cluster_id}-drill-*"
  copy_cluster  = "${local.rds}:cluster:${local.copy}"
  copy_instance = "${local.rds}:db:${local.copy}"
}

data "aws_iam_policy_document" "drill_trust" {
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
      values   = ["repo:*@${var.github_owner_id}/*@${var.github_repo_id}:ref:refs/heads/main"]
    }
  }
}

data "aws_iam_policy_document" "drill" {
  statement {
    sid       = "Look"
    actions   = ["rds:DescribeDBClusters", "rds:DescribeDBInstances"]
    resources = ["*"] # AWS does not allow listing to be narrowed
  }

  statement {
    sid     = "RestoreIntoACopy"
    actions = ["rds:RestoreDBClusterToPointInTime"]
    resources = [
      local.source,
      local.copy_cluster,
      "${local.rds}:subgrp:${module.database.subnet_group}",
      "${local.rds}:cluster-pg:${module.database.parameter_group}",
      "${local.rds}:og:default:*",
    ]
  }

  statement {
    sid = "ManageOnlyCopies"
    actions = [
      "rds:AddTagsToResource",
      "rds:CreateDBInstance",
      "rds:DeleteDBCluster",
      "rds:DeleteDBInstance",
      "rds:EnableHttpEndpoint",
      "rds:ModifyDBCluster",
    ]
    resources = [
      local.copy_cluster,
      local.copy_instance,
    ]
  }

  statement {
    sid     = "AttachCopiesToTheSubnets"
    actions = ["rds:CreateDBInstance"]
    resources = [
      "${local.rds}:subgrp:${module.database.subnet_group}",
      "${local.rds}:pg:default.*",
      "${local.rds}:og:default:*",
    ]
  }

  statement {
    sid       = "RunChecks"
    actions   = ["rds-data:ExecuteStatement"]
    resources = [local.source, local.copy_cluster]
  }

  statement {
    sid       = "ReadTheSourcePassword"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [module.database.secret_arn]
  }

  # RDS names these secrets itself, so they are matched by the cluster they belong to.
  statement {
    sid       = "ReadCopyPasswords"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = ["arn:aws:secretsmanager:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:secret:rds!cluster-*"]

    condition {
      test     = "StringLike"
      variable = "secretsmanager:ResourceTag/aws:rds:primaryDBClusterArn"
      values   = [local.copy_cluster]
    }
  }

  statement {
    sid       = "LetRDSCreateCopyPasswords"
    actions   = ["secretsmanager:CreateSecret", "secretsmanager:TagResource"]
    resources = ["arn:aws:secretsmanager:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:secret:rds!cluster-*"]
  }

  statement {
    sid       = "CheckTheDefaultKey" # RDS asks for this when it creates a managed password
    actions   = ["kms:DescribeKey"]
    resources = ["arn:aws:kms:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:key/*"]
  }

  statement {
    sid       = "ReportResults"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["RestoreDrill"]
    }
  }

  # Belt and braces: even if a rule above is loosened one day, the real database stays safe.
  statement {
    sid       = "NeverTouchTheRealDatabase"
    effect    = "Deny"
    actions   = ["rds:DeleteDBCluster", "rds:ModifyDBCluster", "rds:StopDBCluster"]
    resources = [local.source]
  }
}

resource "aws_iam_role" "drill" {
  name                 = "platform-dev-restore-drill"
  assume_role_policy   = data.aws_iam_policy_document.drill_trust.json
  max_session_duration = 3 * 60 * 60 # a drill can wait a long time for AWS
}

resource "aws_iam_role_policy" "drill" {
  name   = "restore-drill"
  role   = aws_iam_role.drill.id
  policy = data.aws_iam_policy_document.drill.json
}

resource "aws_sns_topic" "alerts" {
  name = "platform-dev-alerts"
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

# Goes off when a drill fails, and also when drills silently stop running.
# It starts in alarm on purpose: backups are unproven until the first drill passes.
resource "aws_cloudwatch_metric_alarm" "unproven_backup" {
  alarm_name          = "${module.database.cluster_id}-backup-unproven"
  alarm_description   = "No restore drill has passed in the last 7 days, so we can't say this database can be recovered."
  namespace           = "RestoreDrill"
  metric_name         = "Success"
  dimensions          = { Database = module.database.cluster_id }
  statistic           = "Maximum"
  period              = 86400
  evaluation_periods  = 7
  datapoints_to_alarm = 7
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
  ok_actions          = [aws_sns_topic.alerts.arn]
}
