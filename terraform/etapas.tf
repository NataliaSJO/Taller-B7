# Etapas del pipeline. La clave es la carpeta del repo que contiene el Dockerfile de la etapa.
# Una etapa nueva se añade aquí y, si debe encadenarse, en step_functions.tf.
locals {
  etapas = {
    webscrapper = {
      repositorio = "${var.proyecto}/webscrapper"
      funcion     = "${var.proyecto}-descarga"
      descripcion = "Etapa 1: descarga los PDF de una gestora a download/"
      memoria     = 256
      timeout     = 300
      # Permisos sobre el bucket: carpetas que lee y carpeta en la que escribe
      lee     = []
      escribe = "download"
      usa_llm = false
    }
    pdf_markdown = {
      repositorio = "${var.proyecto}/pdf-markdown"
      funcion     = "${var.proyecto}-markdown"
      descripcion = "Etapa 2: convierte los PDF de download/ a Markdown en markdown/ (con OCR)"
      memoria     = 3008
      timeout     = 900
      lee         = ["download"]
      escribe     = "markdown"
      usa_llm     = false
    }
    structured_output = {
      repositorio = "${var.proyecto}/structured-output"
      funcion     = "${var.proyecto}-extraccion"
      descripcion = "Etapa 3: extrae con un LLM de Bedrock los datos de los KID de markdown/ a extraction/"
      memoria     = 512
      timeout     = 900
      lee         = ["markdown"]
      escribe     = "extraction"
      usa_llm     = true
    }
    database = {
      repositorio = "${var.proyecto}/database"
      funcion     = "${var.proyecto}-database"
      descripcion = "Etapa 4: carga las extracciones JSON en Aurora PostgreSQL"
      memoria     = 512
      timeout     = 300
      lee         = ["extraction"]
      escribe     = null
      usa_llm     = false
    }
  }

  # Repositorios de ECR: uno por etapa y otro por cada Lambda que no es una etapa (api.tf y web.tf).
  # La clave es la carpeta con el Dockerfile, igual que en etiquetas_imagen.sh.
  repositorios = merge(
    { for etapa, config in local.etapas : etapa => config.repositorio },
    { api = "${var.proyecto}/api", web = "${var.proyecto}/web" },
  )

  modelo_base = replace(var.modelo, "/^(global|eu|us)\\./", "")

  cuenta = data.aws_caller_identity.actual.account_id
  # Los nombres de bucket son únicos en todo AWS: el id de cuenta evita choques
  bucket = "${var.proyecto}-datos-${local.cuenta}"
  # Límite de permisos creado por terraform/bootstrap: obligatorio en todos los roles
  limite_permisos = "arn:aws:iam::${local.cuenta}:policy/taller-b7-limite-permisos"
}
