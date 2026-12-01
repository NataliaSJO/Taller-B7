output "AWS_DEPLOY_ROLE_ARN" {
  description = "Variable de GitHub Actions con este mismo nombre."
  value       = aws_iam_role.despliegue.arn
}

output "TF_STATE_BUCKET" {
  description = "Variable de GitHub Actions con este mismo nombre."
  value       = aws_s3_bucket.estado.bucket
}

output "ROL_ECS_INFRAESTRUCTURA" {
  description = "Rol de infraestructura de la web (infrastructure_role_arn)."
  value       = aws_iam_role.ecs_infraestructura.arn
}

output "ROL_ECS_EJECUCION" {
  description = "Rol de ejecución de la web (execution_role_arn)."
  value       = aws_iam_role.ecs_ejecucion.arn
}
