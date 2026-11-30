terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # El estado vive en S3. El bucket lo crea terraform/bootstrap y se indica al inicializar:
  #   terraform init -backend-config="bucket=<bucket de estado>"
  # use_lockfile bloquea el estado con un objeto .tflock, sin necesidad de DynamoDB.
  backend "s3" {
    key          = "pipeline/terraform.tfstate"
    region       = "eu-west-3"
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Proyecto      = var.proyecto
      GestionadoPor = "terraform"
    }
  }
}

data "aws_caller_identity" "actual" {}
