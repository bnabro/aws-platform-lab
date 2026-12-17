# Runs without an AWS account: terraform test

mock_provider "aws" {
  mock_data "aws_rds_engine_version" {
    defaults = { version_actual = "17.7" }
  }
}

variables {
  name       = "test"
  vpc_id     = "vpc-123"
  subnet_ids = ["subnet-a", "subnet-b"]
}

run "safe_by_default" {
  command = plan

  assert {
    condition     = aws_rds_cluster.this.storage_encrypted && aws_rds_cluster.this.deletion_protection && !aws_rds_cluster.this.skip_final_snapshot
    error_message = "By default the data must be encrypted, protected, and snapshotted before deletion."
  }

  assert {
    condition     = aws_rds_cluster.this.manage_master_user_password && aws_rds_cluster.this.master_password == null
    error_message = "AWS must own the password, so it never reaches Terraform state."
  }

  assert {
    condition     = alltrue([for i in aws_rds_cluster_instance.this : i.publicly_accessible == false])
    error_message = "The database must never be public."
  }

  assert {
    condition     = length(aws_vpc_security_group_ingress_rule.client) == 0
    error_message = "Nobody gets in unless they are named."
  }
}

run "clients_are_groups_not_addresses" {
  command = plan

  variables {
    clients = { api = "sg-api" }
  }

  assert {
    condition     = aws_vpc_security_group_ingress_rule.client["api"].referenced_security_group_id == "sg-api" && aws_vpc_security_group_ingress_rule.client["api"].cidr_ipv4 == null
    error_message = "Access should come from a security group, not an address range."
  }
}

run "refuses_one_subnet" {
  command = plan

  variables {
    subnet_ids = ["subnet-a"]
  }

  expect_failures = [var.subnet_ids]
}

run "always_keeps_backups" {
  command = plan

  variables {
    backup_days = 0
  }

  expect_failures = [var.backup_days]
}
