# Tangent on one AWS server. Use it through `make aws-plan` and `make aws-apply` (infra/aws/aws.sh).
# Nothing here needs the paid plan. While the server runs it uses credits; `make aws-off` stops most of that.
terraform {
  required_version = ">= 1.11"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }
  backend "s3" { # aws.sh fills in the bucket
    key          = "terraform.tfstate"
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = "tangent" }
  }
}

data "aws_caller_identity" "me" {}

locals {
  account = data.aws_caller_identity.me.account_id
  # Without an own name: sslip.io turns 1-2-3-4.sslip.io into 1.2.3.4, so HTTPS works with no sign-up.
  site_address = var.site_address != "" ? var.site_address : "${replace(aws_eip.server.public_ip, ".", "-")}.sslip.io"
}
