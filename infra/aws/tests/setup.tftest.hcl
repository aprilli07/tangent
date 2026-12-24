# Runs without an AWS account: `terraform -chdir=infra/aws init -backend=false`, then `test`.
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_resource "aws_eip" {
    defaults = { public_ip = "203.0.113.7" }
  }
}

variables {
  alert_email = "test@example.com"
}

run "safe_by_default" {
  assert {
    condition     = toset([for r in aws_vpc_security_group_ingress_rule.web : r.from_port]) == toset([80, 443])
    error_message = "Only the website may be open."
  }
  assert {
    condition     = aws_instance.server.metadata_options[0].http_tokens == "required" && aws_instance.server.metadata_options[0].http_put_response_hop_limit == 1
    error_message = "Containers must not reach the server's AWS access."
  }
  assert {
    condition     = aws_instance.server.root_block_device[0].encrypted && aws_instance.server.disable_api_termination && !aws_s3_bucket.data.force_destroy
    error_message = "The data must be encrypted and protected from deletion."
  }
  assert {
    condition     = aws_ssm_parameter.setting["AUTO_STOP"].value == "true" && aws_ssm_parameter.setting["LLM_DAILY_BUDGET_USD"].value == "0"
    error_message = "By default the server switches off at night and spends nothing on AI."
  }
  assert {
    condition     = output.site == "https://203-0-113-7.sslip.io"
    error_message = "Without an own name the address comes from the IP."
  }
  assert {
    condition     = strcontains(aws_iam_role.deploy.assume_role_policy, "repo:aprilli07@159667406/tangent@1491847857:ref:refs/heads/main")
    error_message = "Only this repository's main branch may deploy."
  }
}

run "own_name" {
  variables {
    site_address = "tangent.example.com"
  }
  assert {
    condition     = output.site == "https://tangent.example.com"
    error_message = "An own name wins."
  }
}

run "no_paid_servers" {
  command = plan
  variables {
    instance_type = "m7i.4xlarge"
  }
  expect_failures = [var.instance_type]
}
