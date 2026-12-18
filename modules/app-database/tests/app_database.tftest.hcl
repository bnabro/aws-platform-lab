# Runs without an AWS account: terraform test

mock_provider "aws" {}

variables {
  app      = "brain-on-gain"
  database = "brainongain"
  prefix   = "platform-dev/apps"
}

run "named_and_tagged_for_discovery" {
  command = plan

  assert {
    condition     = aws_secretsmanager_secret.this.name == "platform-dev/apps/brain-on-gain/database"
    error_message = "Apps find their secret by this name."
  }

  assert {
    condition     = aws_secretsmanager_secret.this.tags["Database"] == "brainongain" && aws_secretsmanager_secret.this.tags["PlatformApp"] == "true"
    error_message = "The setup script finds apps and their databases by these tags."
  }
}

run "refuses_names_that_are_not_safe_in_sql" {
  command = plan

  variables {
    database = "brain-on-gain; drop table x"
  }

  expect_failures = [var.database]
}

run "refuses_the_platforms_own_database" {
  command = plan

  variables {
    database = "app"
  }

  expect_failures = [var.database]
}
