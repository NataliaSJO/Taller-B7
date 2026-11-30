output "AWS_DEPLOY_ROLE_ARN" {
  description = "Variable de GitHub Actions con este mismo nombre."
  value       = aws_iam_role.despliegue.arn
}

output "TF_STATE_BUCKET" {
  description = "Variable de GitHub Actions con este mismo nombre."
  value       = aws_s3_bucket.estado.bucket
}
