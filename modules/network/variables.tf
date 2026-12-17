variable "name" {
  description = "Prefix for resource names"
  type        = string
}

variable "cidr" {
  description = "Address range for the whole network. Must be a /16."
  type        = string
  default     = "10.20.0.0/16"

  validation {
    condition     = can(cidrhost(var.cidr, 0)) && endswith(var.cidr, "/16")
    error_message = "Use a /16 range, such as 10.20.0.0/16."
  }
}

variable "zones" {
  description = "How many availability zones to spread across"
  type        = number
  default     = 2

  validation {
    condition     = contains([2, 3], var.zones)
    error_message = "Use 2 or 3 zones. One zone means one data center failure takes everything down."
  }
}

variable "nat" {
  description = "Internet access for private servers: none, one (cheaper, but tied to a single zone) or per_zone"
  type        = string
  default     = "none"

  validation {
    condition     = contains(["none", "one", "per_zone"], var.nat)
    error_message = "nat must be none, one or per_zone."
  }
}
