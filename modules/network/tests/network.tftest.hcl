# Runs without an AWS account: terraform test

mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-east-2a", "us-east-2b", "us-east-2c"] }
  }

  mock_data "aws_region" {
    defaults = { region = "us-east-2" }
  }
}

variables {
  name = "test"
}

run "defaults_are_private_and_free" {
  command = plan

  assert {
    condition     = length(aws_nat_gateway.this) == 0 && length(aws_route.private_internet) == 0
    error_message = "With nat = none there should be no NAT gateway and no way out."
  }

  assert {
    condition     = length(aws_subnet.data) == 2 && length(aws_subnet.private) == 2 && length(aws_subnet.public) == 2
    error_message = "Every layer should exist in both zones."
  }

  assert {
    condition     = alltrue([for s in aws_subnet.public : s.map_public_ip_on_launch != true])
    error_message = "Nothing should get a public address automatically."
  }
}

run "subnets_never_overlap" {
  command = plan

  variables {
    zones = 3
  }

  assert {
    condition = length(distinct(concat(
      values(local.cidrs.public), values(local.cidrs.private), values(local.cidrs.data)
    ))) == 9
    error_message = "Nine subnets should have nine different ranges."
  }

  # Public uses 10.20.0-2, private starts at 10.20.16, data uses 10.20.240-242.
  assert {
    condition     = cidrhost(local.cidrs.private["us-east-2c"], -1) == "10.20.63.255" && cidrhost(local.cidrs.data["us-east-2a"], 0) == "10.20.240.0"
    error_message = "The private block has grown into the data block."
  }
}

run "one_nat_serves_every_zone" {
  command = plan

  variables {
    nat = "one"
  }

  assert {
    condition     = length(aws_nat_gateway.this) == 1 && length(aws_route.private_internet) == 2
    error_message = "One NAT gateway should serve both private subnets."
  }
}

run "nat_per_zone" {
  command = plan

  variables {
    nat   = "per_zone"
    zones = 3
  }

  assert {
    condition     = length(aws_nat_gateway.this) == 3
    error_message = "Each zone should have its own NAT gateway."
  }
}

run "refuses_a_single_zone" {
  command = plan

  variables {
    zones = 1
  }

  expect_failures = [var.zones]
}
