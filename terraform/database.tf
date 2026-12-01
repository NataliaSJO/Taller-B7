# Base de datos Aurora PostgreSQL para los JSON extraídos.
#
# Terraform crea la infraestructura. La carga de los JSON se hace con
# database/cargar_extracciones.py mediante la RDS Data API.

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
}

resource "aws_db_subnet_group" "database" {
  name       = "${var.proyecto}-db"
  subnet_ids = data.aws_subnets.default.ids

  description = "Subredes para Aurora PostgreSQL de ${var.proyecto}"
}

resource "aws_security_group" "database" {
  name        = "${var.proyecto}-database"
  description = "Acceso de red para Aurora PostgreSQL de ${var.proyecto}"
  vpc_id      = data.aws_vpc.default.id

  # La carga usa la RDS Data API por HTTPS y no necesita abrir PostgreSQL a Internet.
  egress {
    description = "Salida necesaria para el servicio RDS"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_rds_cluster" "database" {
  cluster_identifier = "${var.proyecto}-aurora"
  engine             = "aurora-postgresql"
  engine_version     = "16.13"
  database_name      = var.database_name
  master_username    = var.database_username

  # AWS guarda la contraseña en Secrets Manager.
  manage_master_user_password = true

  db_subnet_group_name   = aws_db_subnet_group.database.name
  vpc_security_group_ids = [aws_security_group.database.id]
  enable_http_endpoint   = true
  storage_encrypted      = true
  copy_tags_to_snapshot  = true
  skip_final_snapshot    = true

  serverlessv2_scaling_configuration {
    min_capacity             = 0
    max_capacity             = 1
    seconds_until_auto_pause = 300
  }
}

resource "aws_rds_cluster_instance" "database" {
  identifier                 = "${var.proyecto}-aurora-1"
  cluster_identifier         = aws_rds_cluster.database.id
  engine                     = aws_rds_cluster.database.engine
  engine_version             = aws_rds_cluster.database.engine_version
  instance_class             = "db.serverless"
  auto_minor_version_upgrade = true
  publicly_accessible        = false

  db_subnet_group_name = aws_db_subnet_group.database.name
}
