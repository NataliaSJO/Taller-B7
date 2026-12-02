# Un repositorio de ECR por etapa y otro para la API (local.repositorios en etapas.tf).
resource "aws_ecr_repository" "etapa" {
  for_each = local.repositorios

  name                 = each.value
  image_tag_mutability = "MUTABLE"
}

# Solo se conservan las últimas imágenes de cada repositorio
resource "aws_ecr_lifecycle_policy" "etapa" {
  for_each = local.repositorios

  repository = aws_ecr_repository.etapa[each.key].name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Conservar las 10 imagenes mas recientes"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 10
      }
      action = { type = "expire" }
    }]
  })
}
