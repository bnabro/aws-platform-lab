output "cluster_id" {
  value = aws_rds_cluster.this.cluster_identifier
}

output "cluster_arn" {
  value = aws_rds_cluster.this.arn
}

output "endpoint" {
  value = aws_rds_cluster.this.endpoint
}

output "database" {
  value = aws_rds_cluster.this.database_name
}

output "secret_arn" {
  description = "Where AWS keeps the admin password"
  value       = aws_rds_cluster.this.master_user_secret[0].secret_arn
}

output "subnet_group" {
  value = aws_db_subnet_group.this.name
}

output "parameter_group" {
  value = aws_rds_cluster_parameter_group.this.name
}

output "security_group_id" {
  value = aws_security_group.this.id
}
