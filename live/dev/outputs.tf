output "DRILL_ROLE_ARN" {
  value = aws_iam_role.drill.arn
}

output "DRILL_CLUSTER" {
  value = module.database.cluster_id
}

output "database_endpoint" {
  value = module.database.endpoint
}
