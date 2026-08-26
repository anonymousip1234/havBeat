variable "name" {
  type        = string
  description = "Resource group name — pass module.naming.resource_group_name."
}

variable "location" {
  type        = string
  description = "Azure region."
}

variable "tags" {
  type        = map(string)
  description = "Tags to apply to the resource group."
  default     = {}
}
