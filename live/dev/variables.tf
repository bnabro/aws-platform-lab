variable "github_repo" {
  description = "Repository whose main branch may run the restore drill, as owner/name"
  type        = string
  default     = "bnabro/aws-platform-lab"
}

variable "github_owner_id" {
  description = "Numeric GitHub owner ID"
  type        = string
}

variable "github_repo_id" {
  description = "Numeric GitHub repository ID"
  type        = string
}

variable "alert_email" {
  description = "Where to send alarms. AWS emails a confirmation link first."
  type        = string
  sensitive   = true
}

variable "monthly_budget" {
  description = "Email when the whole account is heading past this many dollars a month"
  type        = string
  default     = "20"
}
