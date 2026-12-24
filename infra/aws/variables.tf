variable "region" {
  type    = string
  default = "us-east-2"
}

variable "instance_type" {
  description = "4 GB of memory, x86, allowed on the Free plan."
  type        = string
  default     = "c7i-flex.large"
  validation {
    condition     = contains(["c7i-flex.large", "m7i-flex.large"], var.instance_type)
    error_message = "Only these fit the site and are allowed on the Free plan."
  }
}

variable "site_address" {
  description = "The site's own name. Empty: one made from the server's IP address."
  type        = string
  default     = ""
}

variable "auto_stop" {
  description = "Back up and switch off every night at 3:00 Toronto time, in case it was forgotten."
  type        = bool
  default     = true
}

variable "llm_daily_budget_usd" {
  description = "Most the site may spend on AI text a day. 0: it uses none."
  type        = number
  default     = 0
}

variable "alert_email" {
  description = "Where warnings about used credits go. Set it in terraform.tfvars, which git ignores."
  type        = string
}

variable "github_subject" {
  description = "Who may deploy: this repository's main branch, in GitHub's format with permanent ids."
  type        = string
  default     = "repo:aprilli07@159667406/tangent@1491847857:ref:refs/heads/main"
}

variable "protect" {
  description = "Refuse to delete the server and the backups. Only `make aws-destroy` turns this off."
  type        = bool
  default     = true
}
