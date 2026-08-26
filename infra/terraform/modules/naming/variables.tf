variable "application_name" {
  type        = string
  description = "Short application name used as the base of every resource name."
  default     = "havbeat"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{2,14}$", var.application_name))
    error_message = "application_name must be 3-15 lowercase alphanumeric characters, starting with a letter (kept short so it still fits Azure's tightest length limits — Key Vault's 24-char cap — once environment and resource-type prefixes are added)."
  }
}

variable "environment" {
  type        = string
  description = "Deployment environment: dev, staging, or prod."

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}
