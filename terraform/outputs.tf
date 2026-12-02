output "repositorios" {
  description = "URL del repositorio de ECR de cada etapa (lo usa el workflow para subir las imágenes)."
  value       = { for etapa, repo in aws_ecr_repository.etapa : etapa => repo.repository_url }
}

output "funciones" {
  description = "Nombre de la función Lambda de cada etapa."
  value       = { for etapa, funcion in aws_lambda_function.etapa : etapa => funcion.function_name }
}

output "imagenes" {
  description = "Imagen desplegada en cada Lambda."
  value       = { for etapa, funcion in aws_lambda_function.etapa : etapa => funcion.image_uri }
}

output "maquina_estados" {
  description = "ARN de la máquina de estados que encadena las etapas."
  value       = aws_sfn_state_machine.pipeline.arn
}

output "aurora_cluster_arn" {
  description = "ARN del clúster Aurora para la RDS Data API."
  value       = aws_rds_cluster.database.arn
}

output "aurora_secret_arn" {
  description = "ARN del secreto administrado por RDS con las credenciales de Aurora."
  value       = aws_rds_cluster.database.master_user_secret[0].secret_arn
}

output "aurora_endpoint" {
  description = "Endpoint SQL de Aurora, útil para herramientas PostgreSQL."
  value       = aws_rds_cluster.database.endpoint
}

output "url_web" {
  description = "Dirección pública de la web (URL de la función Lambda web)."
  value       = aws_lambda_function_url.web.function_url
}

output "url_api" {
  description = "Dirección pública de la API (URL de la función Lambda api). Documentación en <url>/docs."
  value       = aws_lambda_function_url.api.function_url
}
