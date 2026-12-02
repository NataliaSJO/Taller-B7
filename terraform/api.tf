# API HTTP (fase 5): FastAPI en una Lambda con URL de función, que consulta la tabla fondos_kid
# de Aurora. Solo se ejecuta cuando recibe una petición, así que sin uso no cuesta nada.
#
# No es una etapa del pipeline (no está en local.etapas ni en la Step Function): usa el
# repositorio de ECR "api" de local.repositorios y tiene su propio rol, que solo puede consultar
# Aurora con la Data API (sin acceso al bucket ni a Bedrock).

locals {
  funcion_api = "${var.proyecto}-api"
}

resource "aws_iam_role" "api" {
  name               = "${local.funcion_api}-lambda"
  assume_role_policy = data.aws_iam_policy_document.asumir_lambda.json

  permissions_boundary = local.limite_permisos
}

resource "aws_iam_role_policy_attachment" "api_logs" {
  role       = aws_iam_role.api.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "aws_iam_policy_document" "api" {
  statement {
    sid       = "ConsultarAurora"
    actions   = ["rds-data:ExecuteStatement"]
    resources = [aws_rds_cluster.database.arn]
  }

  statement {
    sid       = "LeerContrasenaAurora"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_rds_cluster.database.master_user_secret[0].secret_arn]
  }
}

resource "aws_iam_role_policy" "api" {
  name   = "consultar-aurora"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api.json
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/lambda/${local.funcion_api}"
  retention_in_days = var.dias_retencion_logs
}

resource "aws_lambda_function" "api" {
  function_name = local.funcion_api
  description   = "API HTTP de solo lectura sobre los KID cargados en Aurora"
  package_type  = "Image"
  image_uri     = "${aws_ecr_repository.etapa["api"].repository_url}:${var.etiquetas_imagen["api"]}"
  architectures = ["x86_64"]
  role          = aws_iam_role.api.arn
  memory_size   = 512
  # Aurora puede estar en pausa: la consulta reintenta hasta un minuto mientras despierta
  timeout = 90

  environment {
    variables = {
      AURORA_CLUSTER_ARN = aws_rds_cluster.database.arn
      AURORA_SECRET_ARN  = aws_rds_cluster.database.master_user_secret[0].secret_arn
      AURORA_DATABASE    = var.database_name
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.api.name
  }

  depends_on = [
    aws_iam_role_policy_attachment.api_logs,
    aws_iam_role_policy.api,
  ]
}

# URL pública, sin autenticación: el enunciado permite exponer los datos a través de la API.
# CORS abierto a lectura para que cualquier página (la web incluida) pueda consultarla desde el navegador.
resource "aws_lambda_function_url" "api" {
  function_name      = aws_lambda_function.api.function_name
  authorization_type = "NONE"

  cors {
    allow_origins = ["*"]
    allow_methods = ["GET"]
    max_age       = 3600
  }
}

# Una URL sin autenticación necesita dos permisos: invocar la URL y la función a través de ella
resource "aws_lambda_permission" "api_url" {
  statement_id           = "UrlPublica"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.api.function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

resource "aws_lambda_permission" "api_invocar" {
  statement_id             = "InvocarDesdeUrl"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.api.function_name
  principal                = "*"
  invoked_via_function_url = true
}
