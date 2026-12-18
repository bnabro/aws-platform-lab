# Gives one app its own database on a shared cluster.
#
# Terraform only creates the empty secret. apps/setup.py, run by the "App databases" workflow,
# creates the database and its login role, and writes the role's password into this secret.
# The password is generated and stored in one place, so it never appears in Terraform state.

resource "aws_secretsmanager_secret" "this" {
  name                    = "${var.prefix}/${var.app}/database"
  description             = "Login for the ${var.app} app's own database, ${var.database}. Written by apps/setup.py."
  recovery_window_in_days = var.recovery_days

  # apps/setup.py finds the apps it looks after by these tags.
  tags = {
    App         = var.app
    Database    = var.database
    PlatformApp = "true"
  }
}
