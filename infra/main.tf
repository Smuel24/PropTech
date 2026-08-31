terraform {
  required_version = ">= 1.5"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.region
}

variable "region" {
  type    = string
  default = "us-east-1" # el Learner Lab suele estar en us-east-1
}

variable "bucket_name" {
  description = "Nombre GLOBALMENTE único del bucket de datos crudos"
  type        = string
  # ej: "eafit-si4002-inmobiliaria-raw-<tus-iniciales>"
}

# El bucket donde va todo el raw. S3 persiste entre sesiones del Learner Lab.
resource "aws_s3_bucket" "raw" {
  bucket = var.bucket_name
}

# Cerrar todo acceso público (buena práctica; el bucket es privado).
resource "aws_s3_bucket_public_access_block" "raw" {
  bucket                  = aws_s3_bucket.raw.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

output "bucket" {
  value = aws_s3_bucket.raw.bucket
}
