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

output "APP_SETUP_ROLE_ARN" {
  description = "Set this as the repository variable APP_SETUP_ROLE_ARN"
  value       = aws_iam_role.app_setup.arn
}

output "app_database_secrets" {
  description = "Each app reads its database login from the secret with this name"
  value       = { for app, db in module.app_database : app => db.secret_name }
}
