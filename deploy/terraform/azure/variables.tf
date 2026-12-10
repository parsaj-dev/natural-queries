variable "subscription_id" {
  type        = string
  description = "Azure subscription ID to deploy into."
}

variable "location" {
  type        = string
  description = "Azure region for all resources."
  default     = "canadacentral"
}

variable "resource_group_name" {
  type        = string
  description = "Resource group that holds the app."
  default     = "nq-rg"
}

variable "image_repository" {
  type        = string
  description = "Container image repository on GHCR."
  default     = "ghcr.io/parsaj-dev/natural-queries-api"
}

variable "image_tag" {
  type        = string
  description = "Image tag to run (the CI pipeline passes the commit SHA)."
  default     = "latest"
}

variable "registry_username" {
  type        = string
  description = "GHCR username. Leave empty when the package is public."
  default     = ""
}

variable "registry_password" {
  type        = string
  description = "GHCR token with read:packages. Leave empty when the package is public."
  default     = ""
  sensitive   = true
}

variable "environment" {
  type        = string
  description = "Value of the ENVIRONMENT setting."
  default     = "production"
}

variable "cors_origins" {
  type        = string
  description = "Comma-separated browser origins allowed by CORS."
  default     = "https://naturalqueries.parsaj.dev"
}

variable "groq_api_key" {
  type        = string
  description = "Server-held Groq API key (optional)."
  default     = ""
  sensitive   = true
}

variable "google_api_key" {
  type        = string
  description = "Server-held Google API key (optional)."
  default     = ""
  sensitive   = true
}

variable "budget_email" {
  type        = string
  description = "Email that receives the 50% budget alert. No default: set it in an untracked tfvars or TF_VAR_budget_email."
}

variable "budget_amount" {
  type        = number
  description = "Monthly budget in USD for the resource group. At 100% the app is stopped."
  default     = 1
}

variable "budget_start_date" {
  type        = string
  description = "Budget start; must be the first day of a month (RFC3339)."
  default     = "2026-12-01T00:00:00Z"
}
