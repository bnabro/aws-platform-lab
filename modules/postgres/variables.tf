variable "name" {
  description = "Name of the database cluster"
  type        = string
}

variable "database" {
  description = "Name of the first database inside it"
  type        = string
  default     = "app"
}

variable "vpc_id" {
  type = string
}

variable "subnet_ids" {
  description = "Data subnets, in at least two zones"
  type        = list(string)

  validation {
    condition     = length(var.subnet_ids) >= 2
    error_message = "Aurora needs subnets in at least two zones."
  }
}

variable "clients" {
  description = "Security groups allowed to connect, as name => ID"
  type        = map(string)
  default     = {}
}

variable "major_version" {
  description = "PostgreSQL major version"
  type        = string
  default     = "17"
}

variable "capacity" {
  description = "Aurora capacity units. A minimum of 0 lets it pause when idle, at the cost of a slow first query."
  type = object({
    min = number
    max = number
  })
  default = { min = 0, max = 2 }
}

variable "instances" {
  description = "1 for dev. 2 or more keeps a standby in another zone, ready to take over."
  type        = number
  default     = 1
}

variable "backup_days" {
  description = "How far back you can restore to, in days"
  type        = number
  default     = 7

  validation {
    condition     = var.backup_days >= 1 && var.backup_days <= 35
    error_message = "Aurora keeps backups for 1 to 35 days."
  }
}

variable "protected" {
  description = "Blocks deletion, and takes a final snapshot if protection is ever turned off. Use for anything real."
  type        = bool
  default     = true
}
