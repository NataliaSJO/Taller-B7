variable "region" {
  description = "Región de AWS donde se despliega el pipeline."
  type        = string
  default     = "eu-west-3"
}

variable "proyecto" {
  description = "Prefijo de todos los recursos. Los permisos de terraform/bootstrap dependen de él."
  type        = string
  default     = "taller-b7-fondos"
}

variable "modelo" {
  description = "Perfil de inferencia de Bedrock que usa la etapa 3."
  type        = string
  default     = "mistral.ministral-3-14b-instruct"
}

variable "bedrock_region" {
  description = "Región donde se invoca Bedrock; puede diferir de la región del pipeline."
  type        = string
  default     = "eu-west-1"
}

variable "etiquetas_imagen" {
  description = <<-EOT
    Etiqueta de la imagen de ECR que usa cada etapa (clave = carpeta de la etapa).
    La genera terraform/etiquetas_imagen.sh: es el SHA del último commit que cambió la carpeta
    de la etapa o common/, así que solo cambia (y solo se actualiza la Lambda) cuando cambia su código.
  EOT
  type        = map(string)

  validation {
    condition     = alltrue([for etapa in keys(local.repositorios) : contains(keys(var.etiquetas_imagen), etapa)])
    error_message = "Falta la etiqueta de imagen de alguna etapa o de la API o de la web. Genéralas con: bash terraform/etiquetas_imagen.sh > terraform/imagenes.auto.tfvars.json"
  }
}

variable "programacion" {
  description = "Expresión de EventBridge Scheduler con la que se lanza el pipeline completo."
  type        = string
  default     = "cron(0 9 28 * ? *)" # día 28 de cada mes a las 9:00
}

variable "zona_horaria" {
  description = "Zona horaria de la programación."
  type        = string
  default     = "Europe/Madrid"
}

variable "gestoras_programadas" {
  description = "Gestoras que se procesan automáticamente. bestinver queda fuera: su robots.txt excluye los PDF."
  type        = list(string)
  default     = ["azvalor", "cobas"]
}

variable "pdfs_en_paralelo" {
  description = "Número máximo de PDF que la etapa 2 convierte a la vez (invocaciones simultáneas de su Lambda)."
  type        = number
  default     = 5
}

variable "dias_retencion_logs" {
  description = "Días que se conservan los logs de las Lambdas y de Step Functions en CloudWatch."
  type        = number
  default     = 30
}

variable "database_name" {
  description = "Nombre de la base de datos de Aurora PostgreSQL."
  type        = string
  default     = "fondos"
}

variable "database_username" {
  description = "Usuario maestro de Aurora; la contraseña se guarda en Secrets Manager."
  type        = string
  default     = "postgres"
}

variable "database_min_acu" {
  description = "Capacidad mínima de Aurora Serverless v2."
  type        = number
  default     = 0
}

variable "database_max_acu" {
  description = "Capacidad máxima de Aurora Serverless v2."
  type        = number
  default     = 1
}
