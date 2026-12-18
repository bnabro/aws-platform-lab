output "secret_arn" {
  description = "The app reads its login from here, and passes it to the Data API"
  value       = aws_secretsmanager_secret.this.arn
}

output "secret_name" {
  value = aws_secretsmanager_secret.this.name
}

output "database" {
  value = var.database
}
