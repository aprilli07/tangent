data "aws_ssm_parameter" "amazon_linux" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

data "aws_vpc" "default" {
  default = true
}

# Only the website is open. There is no SSH: `make aws-shell` goes through AWS and needs your sign-in.
resource "aws_security_group" "web" {
  name        = "tangent-web"
  description = "Website only"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "web" {
  for_each          = { http = 80, https = 443 }
  security_group_id = aws_security_group.web.id
  description       = each.key
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = each.value
  to_port           = each.value
}

resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.web.id
  description       = "Images, updates, certificates, YouTube"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_instance" "server" {
  ami                         = data.aws_ssm_parameter.amazon_linux.insecure_value
  instance_type               = var.instance_type
  iam_instance_profile        = aws_iam_instance_profile.server.name
  vpc_security_group_ids      = [aws_security_group.web.id]
  associate_public_ip_address = false # it gets the fixed one below
  user_data = templatefile("${path.module}/boot.sh", {
    bucket = aws_s3_bucket.data.bucket
    region = var.region
    image  = aws_ecr_repository.images.repository_url
  })

  # Shutting down from inside only stops it: the nightly switch-off relies on this.
  instance_initiated_shutdown_behavior = "stop"
  disable_api_termination              = var.protect

  root_block_device {
    volume_type = "gp3"
    volume_size = 30
    encrypted   = true
  }

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1 # containers can't get the server's AWS access
  }

  tags = { Name = "tangent" }

  lifecycle {
    ignore_changes = [ami, user_data, associate_public_ip_address] # the database is on its disk, so never replace it for these
  }

  depends_on = [aws_iam_role_policy.server]
}

resource "aws_eip" "server" {
  domain = "vpc"
  tags   = { Name = "tangent" }
}

resource "aws_eip_association" "server" {
  instance_id   = aws_instance.server.id
  allocation_id = aws_eip.server.id
}

# Settings the server reads when it starts. The secret ones are added by `make aws-settings`, not here,
# so they never end up in Terraform's state.
resource "aws_ssm_parameter" "setting" {
  for_each = {
    SITE_ADDRESS         = local.site_address
    AUTO_STOP            = tostring(var.auto_stop)
    LLM_DAILY_BUDGET_USD = tostring(var.llm_daily_budget_usd)
  }
  name  = "/tangent/${each.key}"
  type  = "String"
  value = each.value
}

# The one thing GitHub may ask of the server: install the newest release.
resource "aws_ssm_document" "deploy" {
  name            = "tangent-deploy"
  document_type   = "Command"
  document_format = "JSON"
  content = jsonencode({
    schemaVersion = "2.2"
    description   = "Install the newest release"
    mainSteps = [{
      action = "aws:runShellScript"
      name   = "deploy"
      inputs = { timeoutSeconds = "1500", runCommand = ["/usr/local/bin/tangent-release"] }
    }]
  })
}
