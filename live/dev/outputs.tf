output "DRILL_ROLE_ARN" {
  value = aws_iam_role.drill.arn
}

output "DRILL_CLUSTER" {
  value = module.database.cluster_id
}

output "database_endpoint" {
  value = module.database.endpoint
}

output "plan_role_arn" {
  description = "Set this as the repository variable PLAN_ROLE_ARN"
  value       = aws_iam_role.plan.arn
}
