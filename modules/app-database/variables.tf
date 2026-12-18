variable "app" {
  description = "The app's name, used in the secret's name, like brain-on-gain"
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,40}$", var.app))
    error_message = "Use lower-case letters, digits and dashes."
  }
}

variable "database" {
  description = "The database and login role to create for it. Postgres names: lower case, digits, underscores."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9_]{1,40}$", var.database)) && !contains(["postgres", "app", "rdsadmin", "template0", "template1"], var.database)
    error_message = "Use lower case, digits and underscores, and not a name Postgres or the platform already uses."
  }
}

variable "prefix" {
  description = "Where the secret's name starts, like platform-dev/apps"
  type        = string
}

variable "recovery_days" {
  description = "How long a deleted secret can still be recovered. 0 deletes at once, which suits throwaway dev environments."
  type        = number
  default     = 30

  validation {
    condition     = var.recovery_days == 0 || (var.recovery_days >= 7 && var.recovery_days <= 30)
    error_message = "AWS allows 0, or 7 to 30 days."
  }
}
