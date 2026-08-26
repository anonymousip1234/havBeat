variable "location" {
  type        = string
  description = "Azure region for the Terraform remote-state storage account."
  default     = "eastus"
}

variable "application_name" {
  type        = string
  description = "Must match the value passed to every environment's naming module."
  default     = "havbeat"
}

variable "state_container_name" {
  type        = string
  description = "Blob container holding every environment's state file, each under its own key."
  default     = "tfstate"
}
