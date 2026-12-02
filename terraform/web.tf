# Web de consulta: obtiene los datos por HTTP de la API, sin permisos de Aurora.

locals {
  funcion_web = "${var.proyecto}-web"
}

resource "aws_iam_role" "web" {
  name               = "${local.funcion_web}-lambda"
  assume_role_policy = data.aws_iam_policy_document.asumir_lambda.json

  permissions_boundary = local.limite_permisos
}

resource "aws_iam_role_policy_attachment" "web_logs" {
  role       = aws_iam_role.web.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_cloudwatch_log_group" "web" {
  name              = "/aws/lambda/${local.funcion_web}"
  retention_in_days = var.dias_retencion_logs
}

resource "aws_lambda_function" "web" {
  function_name = local.funcion_web
  description   = "Web: página de consulta de los KID y sus datos de la API"
  package_type  = "Image"
  image_uri     = "${aws_ecr_repository.etapa["web"].repository_url}:${var.etiquetas_imagen["web"]}"
  architectures = ["x86_64"]
  role          = aws_iam_role.web.arn
  memory_size   = 512
  # Aurora puede estar en pausa: la consulta reintenta hasta un minuto mientras despierta
  timeout = 90

  environment {
    variables = {
      API_URL = aws_lambda_function_url.api.function_url
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.web.name
  }

  depends_on = [
    aws_iam_role_policy_attachment.web_logs,
  ]
}

# URL pública, sin autenticación: es una web de consulta de documentos públicos
resource "aws_lambda_function_url" "web" {
  function_name      = aws_lambda_function.web.function_name
  authorization_type = "NONE"
}

# Una URL sin autenticación necesita dos permisos: invocar la URL y la función a través de ella
resource "aws_lambda_permission" "web_url" {
  statement_id           = "UrlPublica"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.web.function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

resource "aws_lambda_permission" "web_invocar" {
  statement_id             = "InvocarDesdeUrl"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.web.function_name
  principal                = "*"
  invoked_via_function_url = true
}
