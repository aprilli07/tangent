output "site" {
  value = "https://${local.site_address}"
}

output "ip" {
  value = aws_eip.server.public_ip
}

output "instance" {
  value = aws_instance.server.id
}

output "bucket" {
  value = aws_s3_bucket.data.bucket
}

output "image" {
  value = aws_ecr_repository.images.repository_url
}

output "deploy_role" {
  value = aws_iam_role.deploy.arn
}
