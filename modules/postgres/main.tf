data "aws_rds_engine_version" "this" {
  engine  = "aurora-postgresql"
  version = var.major_version
  latest  = true
}

resource "aws_db_subnet_group" "this" {
  name       = var.name
  subnet_ids = var.subnet_ids
}

resource "aws_security_group" "this" {
  name        = "${var.name}-database"
  description = "Postgres, from named clients only"
  vpc_id      = var.vpc_id

  tags = { Name = "${var.name}-database" }
}

# Access is granted to a security group, never to an address range.
resource "aws_vpc_security_group_ingress_rule" "client" {
  for_each = var.clients

  security_group_id            = aws_security_group.this.id
  description                  = "Postgres from ${each.key}"
  referenced_security_group_id = each.value
  from_port                    = 5432
  to_port                      = 5432
  ip_protocol                  = "tcp"
}

resource "aws_rds_cluster_parameter_group" "this" {
  name   = "${var.name}-postgres${var.major_version}"
  family = "aurora-postgresql${var.major_version}"

  parameter {
    name         = "rds.force_ssl"
    value        = "1"
    apply_method = "pending-reboot" # how AWS stores it; anything else shows as a change on every plan
  }

  parameter {
    name  = "log_min_duration_statement"
    value = "1000" # log anything slower than a second
  }
}

resource "aws_cloudwatch_log_group" "postgres" {
  name              = "/aws/rds/cluster/${var.name}/postgresql"
  retention_in_days = 30
}

resource "aws_rds_cluster" "this" {
  cluster_identifier = var.name
  engine             = "aurora-postgresql"
  engine_version     = data.aws_rds_engine_version.this.version_actual
  engine_mode        = "provisioned" # what AWS calls it, even for Serverless v2
  database_name      = var.database

  # AWS creates, stores and rotates the password. It never appears in Terraform state.
  master_username             = "postgres"
  manage_master_user_password = true

  iam_database_authentication_enabled = true
  enable_http_endpoint                = true # lets the restore drill run SQL without being inside the network

  db_subnet_group_name            = aws_db_subnet_group.this.name
  vpc_security_group_ids          = [aws_security_group.this.id]
  db_cluster_parameter_group_name = aws_rds_cluster_parameter_group.this.name

  storage_encrypted               = true
  backup_retention_period         = var.backup_days
  preferred_backup_window         = "08:00-08:30" # UTC
  preferred_maintenance_window    = "sun:09:00-sun:09:30"
  copy_tags_to_snapshot           = true
  enabled_cloudwatch_logs_exports = ["postgresql"]

  deletion_protection       = var.protected
  skip_final_snapshot       = !var.protected
  final_snapshot_identifier = var.protected ? "${var.name}-final" : null

  serverlessv2_scaling_configuration {
    min_capacity             = var.capacity.min
    max_capacity             = var.capacity.max
    seconds_until_auto_pause = var.capacity.min == 0 ? 600 : null
  }

  lifecycle {
    ignore_changes = [engine_version] # AWS applies minor updates in the maintenance window
  }

  depends_on = [aws_cloudwatch_log_group.postgres]
}

resource "aws_rds_cluster_instance" "this" {
  count = var.instances

  identifier          = "${var.name}-${count.index + 1}"
  cluster_identifier  = aws_rds_cluster.this.id
  engine              = aws_rds_cluster.this.engine
  engine_version      = aws_rds_cluster.this.engine_version
  instance_class      = "db.serverless"
  publicly_accessible = false
  promotion_tier      = count.index # 0 and 1 scale together, so a standby is always big enough

  lifecycle {
    ignore_changes = [engine_version]
  }
}
