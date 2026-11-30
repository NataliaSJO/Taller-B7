variable "region" {
  description = "Región de AWS."
  type        = string
  default     = "eu-west-3"
}

variable "proyecto" {
  description = "Prefijo de los recursos. Debe coincidir con el de terraform/variables.tf."
  type        = string
  default     = "taller-b7-fondos"
}

variable "sub_github" {
  description = <<-EOT
    Claim `sub` del token OIDC de GitHub que puede desplegar. Los repositorios nuevos incluyen los
    ids numéricos del propietario y del repositorio (formato inmutable): así, si alguien borra y
    recrea un repositorio con el mismo nombre, no hereda el acceso.
  EOT
  type        = string
  default     = "repo:NataliaSJO@236339866/Taller-B7@1474434117:ref:refs/heads/main"
}

variable "miembros" {
  description = "Usuarios de IAM del equipo que se crean (p. ej. [\"b7-ana\", \"b7-luis\"]). Definir en terraform.tfvars, que no se versiona."
  type        = set(string)
  default     = []
}
