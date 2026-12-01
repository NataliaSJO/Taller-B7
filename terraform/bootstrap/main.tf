# Arranque: lo aplica UNA vez, en local, quien administra la cuenta de AWS.
#
# Crea lo que el resto necesita para existir: bucket del estado, confianza GitHub -> AWS (OIDC),
# rol de despliegue, límite de permisos y grupo del equipo. Está separado del Terraform principal
# para que nadie pueda ampliarse permisos con un simple merge en main.

terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # El bucket lo crea este mismo bootstrap: en una cuenta nueva hay que comentar este bloque, hacer
  # el primer apply, descomentarlo y mover el estado con `terraform init -migrate-state`.
  #   terraform init -backend-config="bucket=<bucket de estado>"
  # GitHub Actions no tiene acceso a esta clave, solo a pipeline/.
  backend "s3" {
    key          = "bootstrap/terraform.tfstate"
    region       = "eu-west-3"
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Proyecto      = var.proyecto
      GestionadoPor = "terraform-bootstrap"
    }
  }
}

data "aws_caller_identity" "actual" {}

locals {
  cuenta        = data.aws_caller_identity.actual.account_id
  bucket_estado = "${var.proyecto}-estado-${local.cuenta}"
  arn_datos     = "arn:aws:s3:::${var.proyecto}-datos-${local.cuenta}"
  arn_logs      = "arn:aws:logs:${var.region}:${local.cuenta}:log-group:/aws/lambda/${var.proyecto}-*"
  arn_logs_ecs  = "arn:aws:logs:${var.region}:${local.cuenta}:log-group:/ecs/${var.proyecto}-*"
  arn_roles     = "arn:aws:iam::${local.cuenta}:role/${var.proyecto}-*"
  arn_lambdas   = "arn:aws:lambda:${var.region}:${local.cuenta}:function:${var.proyecto}-*"
  arn_estados   = "arn:aws:states:${var.region}:${local.cuenta}:stateMachine:${var.proyecto}*"
  arn_ejecucion = "arn:aws:states:${var.region}:${local.cuenta}:execution:${var.proyecto}*"
  arn_ecr       = "arn:aws:ecr:${var.region}:${local.cuenta}:repository/${var.proyecto}/*"
  arn_rds       = "arn:aws:rds:${var.region}:${local.cuenta}"
  arn_aurora    = "${local.arn_rds}:cluster:${var.proyecto}-*"
  # Contraseña maestra que Aurora crea y guarda en Secrets Manager (manage_master_user_password)
  arn_secreto = "arn:aws:secretsmanager:${var.region}:${local.cuenta}:secret:rds!cluster-*"
  # Clúster, servicio, despliegues y tareas de la web
  arn_ecs = "arn:aws:ecs:${var.region}:${local.cuenta}:*/*${var.proyecto}*"
}

# --- Estado de Terraform ----------------------------------------------------------------

resource "aws_s3_bucket" "estado" {
  bucket = local.bucket_estado

  lifecycle {
    prevent_destroy = true
  }
}

# Permite recuperar un estado anterior si uno se corrompe
resource "aws_s3_bucket_versioning" "estado" {
  bucket = aws_s3_bucket.estado.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "estado" {
  bucket = aws_s3_bucket.estado.id

  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = true
  restrict_public_buckets = true
}

# --- Confianza GitHub -> AWS ------------------------------------------------------------

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_policy_document" "asumir_despliegue" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    # Solo la rama main de este repositorio: ni otras ramas, ni pull requests, ni forks
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = [var.sub_github]
    }
  }
}

resource "aws_iam_role" "despliegue" {
  # Fuera del prefijo ${var.proyecto}-: el rol no puede modificarse a sí mismo
  name                 = "taller-b7-github-deploy"
  assume_role_policy   = data.aws_iam_policy_document.asumir_despliegue.json
  max_session_duration = 3600
}

# --- Permisos de GitHub Actions ---------------------------------------------------------

data "aws_iam_policy_document" "despliegue" {
  statement {
    sid       = "EstadoListar"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.estado.arn]
  }

  statement {
    sid     = "Estado"
    actions = ["s3:GetObject", "s3:PutObject"]
    resources = [
      "${aws_s3_bucket.estado.arn}/pipeline/terraform.tfstate",
      "${aws_s3_bucket.estado.arn}/pipeline/terraform.tfstate.tflock",
    ]
  }

  # Borrar solo el bloqueo, nunca el estado
  statement {
    sid       = "EstadoDesbloquear"
    actions   = ["s3:DeleteObject"]
    resources = ["${aws_s3_bucket.estado.arn}/pipeline/terraform.tfstate.tflock"]
  }

  # Configuración del bucket de datos. El ARN es el del bucket, sin /*: no da acceso a los documentos
  statement {
    sid = "BucketDatos"
    actions = [
      "s3:CreateBucket", "s3:Get*", "s3:List*", "s3:PutBucket*", "s3:PutEncryptionConfiguration",
      "s3:PutLifecycleConfiguration", "s3:TagResource", "s3:UntagResource",
    ]
    resources = [local.arn_datos]
  }

  # Estas acciones no admiten limitarse a un recurso
  statement {
    sid       = "SinRecurso"
    actions   = ["ecr:GetAuthorizationToken", "logs:DescribeLogGroups", "states:ValidateStateMachineDefinition"]
    resources = ["*"]
  }

  # Consultas y altas de la base de datos y la web que no admiten limitarse a un recurso
  statement {
    sid = "SinRecursoDatosYWeb"
    actions = [
      "rds:Describe*", "ec2:DescribeVpcs", "ec2:DescribeSubnets", "ec2:DescribeSecurityGroups",
      "ec2:DescribeAvailabilityZones", "ec2:DescribeVpcAttribute", "elasticloadbalancing:Describe*",
      "ecs:CreateCluster", "ecs:RegisterTaskDefinition", "ecs:DescribeTaskDefinition", "ecs:List*",
    ]
    resources = ["*"]
  }

  statement {
    sid = "AuroraRed"
    actions = [
      "ec2:CreateSecurityGroup", "ec2:DeleteSecurityGroup", "ec2:CreateTags",
      "ec2:AuthorizeSecurityGroupIngress", "ec2:AuthorizeSecurityGroupEgress",
      "ec2:RevokeSecurityGroupIngress", "ec2:RevokeSecurityGroupEgress",
    ]
    resources = ["*"]
  }

  statement {
    sid     = "Aurora"
    actions = ["rds:*"]
    resources = [
      local.arn_aurora,
      "${local.arn_rds}:db:${var.proyecto}-*",
      "${local.arn_rds}:subgrp:${var.proyecto}-*",
      "${local.arn_rds}:cluster-snapshot:${var.proyecto}-*",
    ]
  }

  # El límite de permisos debe permitir los recursos que Terraform crea para Aurora.

  # Crear el clúster exige permiso también sobre los grupos por defecto que usa
  statement {
    sid     = "AuroraGruposPorDefecto"
    actions = ["rds:CreateDBCluster", "rds:CreateDBInstance", "rds:ModifyDBCluster", "rds:ModifyDBInstance"]
    resources = [
      "${local.arn_rds}:cluster-pg:default*",
      "${local.arn_rds}:pg:default*",
      "${local.arn_rds}:og:default*",
      "${local.arn_rds}:subgrp:default*",
    ]
  }

  # Que Aurora cree su contraseña. Sin GetSecretValue: GitHub no puede leerla
  statement {
    sid       = "AuroraContrasena"
    actions   = ["secretsmanager:CreateSecret", "secretsmanager:TagResource", "secretsmanager:DescribeSecret"]
    resources = [local.arn_secreto]
  }

  statement {
    sid       = "AuroraClave"
    actions   = ["kms:DescribeKey"]
    resources = ["arn:aws:kms:${var.region}:${local.cuenta}:key/*"]
  }

  # Rol que AWS necesita la primera vez que se usa RDS en la cuenta
  statement {
    sid       = "AuroraRolDeServicio"
    actions   = ["iam:CreateServiceLinkedRole"]
    resources = ["arn:aws:iam::${local.cuenta}:role/aws-service-role/rds.amazonaws.com/AWSServiceRoleForRDS"]

    condition {
      test     = "StringEquals"
      variable = "iam:AWSServiceName"
      values   = ["rds.amazonaws.com"]
    }
  }

  statement {
    sid       = "Ecs"
    actions   = ["ecs:*"]
    resources = [local.arn_ecs]
  }

  # Los dos roles de ECS los crea este bootstrap: GitHub solo puede entregarlos a ECS
  statement {
    sid       = "EcsPassRole"
    actions   = ["iam:PassRole", "iam:GetRole"]
    resources = [aws_iam_role.ecs_infraestructura.arn, aws_iam_role.ecs_ejecucion.arn]

    condition {
      test     = "StringEqualsIfExists"
      variable = "iam:PassedToService"
      values   = ["ecs.amazonaws.com", "ecs-tasks.amazonaws.com"]
    }
  }

  statement {
    sid       = "Ecr"
    actions   = ["ecr:*"]
    resources = [local.arn_ecr]
  }

  statement {
    sid       = "Lambdas"
    actions   = ["lambda:*"]
    resources = [local.arn_lambdas]
  }

  statement {
    sid       = "Logs"
    actions   = ["logs:*"]
    resources = [local.arn_logs, local.arn_logs_ecs]
  }

  statement {
    sid       = "StepFunctions"
    actions   = ["states:*"]
    resources = [local.arn_estados]
  }

  statement {
    sid       = "Scheduler"
    actions   = ["scheduler:*"]
    resources = ["arn:aws:scheduler:${var.region}:${local.cuenta}:schedule/default/${var.proyecto}-*"]
  }

  statement {
    sid = "IamGestionar"
    actions = [
      "iam:GetRole", "iam:GetRolePolicy", "iam:ListRolePolicies", "iam:ListAttachedRolePolicies",
      "iam:ListInstanceProfilesForRole", "iam:UpdateRole", "iam:UpdateRoleDescription",
      "iam:UpdateAssumeRolePolicy", "iam:TagRole", "iam:UntagRole", "iam:DeleteRole",
    ]
    resources = [local.arn_roles]
  }

  # Solo se pueden crear o ampliar roles que lleven el límite de permisos
  statement {
    sid = "IamSoloConLimite"
    actions = [
      "iam:CreateRole", "iam:PutRolePolicy", "iam:DeleteRolePolicy",
      "iam:AttachRolePolicy", "iam:DetachRolePolicy", "iam:PutRolePermissionsBoundary",
    ]
    resources = [local.arn_roles]

    condition {
      test     = "StringEquals"
      variable = "iam:PermissionsBoundary"
      values   = [aws_iam_policy.limite.arn]
    }
  }

  statement {
    sid       = "IamPassRole"
    actions   = ["iam:PassRole"]
    resources = [local.arn_roles]

    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["lambda.amazonaws.com", "states.amazonaws.com", "scheduler.amazonaws.com", "ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "despliegue" {
  name   = "desplegar-pipeline"
  role   = aws_iam_role.despliegue.id
  policy = data.aws_iam_policy_document.despliegue.json
}

# --- Web (ECS Express Mode) --------------------------------------------------------------
# Roles que AWS exige para publicar la web. Están aquí, y no en terraform/, porque el de
# infraestructura gestiona balanceadores y red: así no hay que ampliar el límite de permisos.

data "aws_iam_policy_document" "asumir_ecs" {
  for_each = toset(["ecs.amazonaws.com", "ecs-tasks.amazonaws.com"])

  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = [each.key]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.cuenta]
    }
  }
}

resource "aws_iam_role" "ecs_infraestructura" {
  name               = "taller-b7-ecs-infraestructura"
  assume_role_policy = data.aws_iam_policy_document.asumir_ecs["ecs.amazonaws.com"].json
}

resource "aws_iam_role_policy_attachment" "ecs_infraestructura" {
  role       = aws_iam_role.ecs_infraestructura.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSInfrastructureRoleforExpressGatewayServices"
}

# Descargar la imagen de ECR y escribir los registros
resource "aws_iam_role" "ecs_ejecucion" {
  name               = "taller-b7-ecs-ejecucion"
  assume_role_policy = data.aws_iam_policy_document.asumir_ecs["ecs-tasks.amazonaws.com"].json
}

resource "aws_iam_role_policy_attachment" "ecs_ejecucion" {
  role       = aws_iam_role.ecs_ejecucion.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

# --- Límite de permisos -----------------------------------------------------------------
# Techo de lo que puede hacer cualquier rol creado desde GitHub Actions, diga lo que diga su
# política. Si el grupo añade servicios (base de datos, secretos...), se amplía aquí.

data "aws_iam_policy_document" "limite" {
  statement {
    sid       = "DatosListar"
    actions   = ["s3:ListBucket"]
    resources = [local.arn_datos]
  }

  statement {
    sid       = "Datos"
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${local.arn_datos}/*"]
  }

  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [local.arn_logs]
  }

  statement {
    sid     = "Bedrock"
    actions = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    resources = [
      "arn:aws:bedrock:*::foundation-model/*",
      "arn:aws:bedrock:*:${local.cuenta}:inference-profile/*",
    ]
  }

  statement {
    sid       = "Encadenar"
    actions   = ["lambda:InvokeFunction", "states:StartExecution"]
    resources = [local.arn_lambdas, local.arn_estados]
  }

  # Consultar y cargar la base de datos con la Data API
  statement {
    sid = "BaseDatos"
    actions = [
      "rds-data:ExecuteStatement", "rds-data:BatchExecuteStatement", "rds-data:BeginTransaction",
      "rds-data:CommitTransaction", "rds-data:RollbackTransaction",
    ]
    resources = [local.arn_aurora]
  }

  statement {
    sid       = "BaseDatosContrasena"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [local.arn_secreto]
  }

  # Terraform debe poder crear y mantener el clúster Aurora y su secreto.
  statement {
    sid     = "AuroraEnLimite"
    actions = ["rds:*"]
    resources = [
      local.arn_aurora,
      "${local.arn_rds}:db:${var.proyecto}-*",
      "${local.arn_rds}:subgrp:${var.proyecto}-*",
      "${local.arn_rds}:cluster-snapshot:${var.proyecto}-*",
    ]
  }

  statement {
    sid     = "AuroraGruposPorDefectoEnLimite"
    actions = ["rds:CreateDBCluster", "rds:CreateDBInstance", "rds:ModifyDBCluster", "rds:ModifyDBInstance"]
    resources = [
      "${local.arn_rds}:cluster-pg:default*",
      "${local.arn_rds}:pg:default*",
      "${local.arn_rds}:og:default*",
      "${local.arn_rds}:subgrp:default*",
    ]
  }

  statement {
    sid       = "AuroraSecretoEnLimite"
    actions   = ["secretsmanager:CreateSecret", "secretsmanager:TagResource", "secretsmanager:DescribeSecret"]
    resources = [local.arn_secreto]
  }

  statement {
    sid = "AuroraRedEnLimite"
    actions = [
      "ec2:CreateSecurityGroup", "ec2:DeleteSecurityGroup", "ec2:CreateTags",
      "ec2:AuthorizeSecurityGroupIngress", "ec2:AuthorizeSecurityGroupEgress",
      "ec2:RevokeSecurityGroupIngress", "ec2:RevokeSecurityGroupEgress",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_policy" "limite" {
  name   = "taller-b7-limite-permisos"
  policy = data.aws_iam_policy_document.limite.json
}

# --- Equipo -----------------------------------------------------------------------------

data "aws_iam_policy_document" "equipo" {
  statement {
    sid       = "DatosListar"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [local.arn_datos]
  }

  # Sin DeleteObject: nadie borra el histórico por error
  statement {
    sid       = "Datos"
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${local.arn_datos}/*"]
  }

  statement {
    sid     = "Bedrock"
    actions = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    resources = [
      "arn:aws:bedrock:*::foundation-model/*",
      "arn:aws:bedrock:*:${local.cuenta}:inference-profile/*",
    ]
  }

  statement {
    sid = "EjecutarYDepurar"
    actions = [
      "lambda:GetFunction", "lambda:InvokeFunction",
      "states:DescribeStateMachine", "states:StartExecution", "states:ListExecutions",
      "states:DescribeExecution", "states:GetExecutionHistory", "states:StopExecution",
      "logs:DescribeLogStreams", "logs:GetLogEvents", "logs:FilterLogEvents",
    ]
    resources = [local.arn_lambdas, local.arn_estados, local.arn_ejecucion, local.arn_logs, "${local.arn_logs}:*"]
  }

  # Consultar la base de datos y la web para depurar
  statement {
    sid = "BaseDatosYWeb"
    actions = [
      "rds-data:ExecuteStatement", "secretsmanager:GetSecretValue", "ecs:Describe*", "ecs:List*",
      "logs:DescribeLogStreams", "logs:GetLogEvents", "logs:FilterLogEvents",
    ]
    resources = [local.arn_aurora, local.arn_secreto, local.arn_ecs, local.arn_logs_ecs, "${local.arn_logs_ecs}:*"]
  }

  # Listados que necesita la consola; no admiten limitarse a un recurso
  statement {
    sid = "ListarEnConsola"
    actions = [
      "s3:ListAllMyBuckets", "lambda:ListFunctions", "states:ListStateMachines", "logs:DescribeLogGroups",
      "bedrock:ListFoundationModels", "bedrock:ListInferenceProfiles", "cloudwatch:GetMetricData",
      "rds:DescribeDBClusters", "rds:DescribeDBInstances", "ecs:ListClusters",
    ]
    resources = ["*"]
  }

  # Cada persona gestiona su propio segundo factor
  statement {
    sid = "MfaPropio"
    actions = [
      "iam:GetUser", "iam:ListMFADevices", "iam:CreateVirtualMFADevice",
      "iam:EnableMFADevice", "iam:ResyncMFADevice",
    ]
    resources = [
      "arn:aws:iam::${local.cuenta}:user/$${aws:username}",
      "arn:aws:iam::${local.cuenta}:mfa/*",
    ]
  }
}

resource "aws_iam_group" "equipo" {
  name = "taller-b7-equipo"
}

resource "aws_iam_group_policy" "equipo" {
  name   = "trabajar-en-el-pipeline"
  group  = aws_iam_group.equipo.name
  policy = data.aws_iam_policy_document.equipo.json
}

# Cambiar la propia contraseña y usar `aws login` (credenciales temporales, sin claves de acceso)
resource "aws_iam_group_policy_attachment" "equipo" {
  for_each = toset(["IAMUserChangePassword", "SignInLocalDevelopmentAccess"])

  group      = aws_iam_group.equipo.name
  policy_arn = "arn:aws:iam::aws:policy/${each.key}"
}

# Usuarios sin contraseña ni claves: la contraseña inicial se pone en la consola para que no
# quede guardada en el estado de Terraform
resource "aws_iam_user" "miembro" {
  for_each = var.miembros

  name          = each.key
  force_destroy = true
}

resource "aws_iam_user_group_membership" "miembro" {
  for_each = var.miembros

  user   = aws_iam_user.miembro[each.key].name
  groups = [aws_iam_group.equipo.name]
}
