# Puesta en marcha y permisos del equipo

## 1. Accesos en GitHub (cuenta propietaria del repositorio)

1. *Settings > Collaborators*: invitar a las otras cuatro personas. En un repositorio personal todas reciben permiso de escritura.
2. Subir esta base a `main` antes del paso 3, porque después solo se entra por pull request.
3. *Settings > Rules > Rulesets > New branch ruleset* sobre `main`:
   - exigir pull request con 1 aprobación;
   - exigir los checks `comprobar` e `imagen ...` (aparecen tras la primera pull request);
   - bloquear force push y borrado.

La regla importa porque **un merge en `main` despliega en AWS**.

## 2. Arranque de AWS (una persona, una sola vez)

Con credenciales de administración de la cuenta del grupo:

```bash
cd terraform/bootstrap
# opcional, fichero terraform.tfvars (no se versiona):  miembros = ["b7-persona1", "b7-persona2"]
terraform init
terraform plan      # revisar: 11 recursos, más 2 por cada miembro
terraform apply
```

El estado de este paso queda en un fichero local: quien lo aplique debe guardar una copia de `terraform.tfstate`. No se sube al repositorio.

Después:

1. *GitHub > Settings > Secrets and variables > Actions > Variables*: crear `AWS_DEPLOY_ROLE_ARN` y `TF_STATE_BUCKET` con los valores que muestra `terraform output`. Son variables, no secretos.
2. Consola de IAM: poner contraseña inicial a cada miembro (con cambio obligatorio). Cada persona activa su MFA.
3. Consola de Bedrock en `eu-west-3`: probar que el modelo de la variable `modelo` responde. Algunos modelos de terceros piden aceptar condiciones la primera vez.
4. *GitHub > Actions > Deploy > Run workflow* en `main`.
5. Step Functions > `taller-b7-fondos` > *Start execution* con `{"prefijo": "azvalor"}`.

## 3. Quién puede hacer qué

| Identidad | Puede | No puede | Por qué |
|---|---|---|---|
| Persona del equipo en GitHub | Crear ramas y pull requests, revisar, fusionar con aprobación | Subir directo a `main` (con la regla activa) | Todo cambio desplegado lo ha visto otra persona |
| Persona del equipo en AWS (`taller-b7-equipo`) | Leer y escribir documentos, invocar Bedrock, lanzar el pipeline, ver logs | Borrar documentos, cambiar infraestructura o permisos | Suficiente para desarrollar; la infraestructura solo cambia por Terraform |
| CI (pull requests) | Pruebas, linter, `terraform validate`, construir imágenes | Acceder a AWS | El código de una pull request aún no está revisado |
| Deploy (`taller-b7-github-deploy`) | Gestionar recursos `taller-b7-fondos-*` | Leer los documentos directamente, tocar otros proyectos, modificarse a sí mismo | Solo lo asume la rama `main` de este repositorio |
| Cada Lambda | Leer la carpeta anterior y escribir la suya; la etapa 3 además invoca un único modelo | Lo demás | Mínimo privilegio |
| Administración | Aplicar `terraform/bootstrap` | | Única vía para ampliar permisos |

El **límite de permisos** (`taller-b7-limite-permisos`) es un techo para todos los roles que cree GitHub Actions. Sin él, quien fusionara código podría crear un rol administrador.

Para la base de datos, la API y la web habrá que ampliar en `terraform/bootstrap/main.tf` la política de despliegue y el límite (por ejemplo RDS, Secrets Manager, ECS), y volver a aplicarlo con administración.

## 4. Trabajo diario

```bash
git switch main && git pull
git switch -c <nombre>/<tarea>
# cambios, pytest, ruff check .
git add <ficheros> && git commit -m "..."
git push -u origin HEAD      # y abrir la pull request
```

Propuesta de reparto (a decidir por el grupo):

| Persona | Área | Carpetas |
|---|---|---|
| 1 | Captura y pruebas de las webs | `webscrapper/`, `tests/` |
| 2 | Extracción y revisión de calidad | `pdf_markdown/`, `structured_output/` |
| 3 | Base de datos y carga sin duplicados | carpeta nueva |
| 4 | API y aplicación web | carpetas nuevas |
| 5 | Terraform, permisos, despliegue y README | `terraform/`, `.github/` |

## 5. Seguridad

El repositorio es público: no subir claves, contraseñas, `.env`, `*.tfvars` ni estado de Terraform. `.gitignore` ya excluye los tres últimos. Si una clave se sube por error, hay que desactivarla en AWS; borrarla del commit no basta.
