# Guía para asistentes de programación

Práctica B7: ver `README.md` (arquitectura y estado) y `docs/PUESTA_EN_MARCHA.md` (permisos y flujo).

- Código, comentarios y documentación en español.
- Cada gestora en `webscrapper/gestora_<nombre>.py`; lo común en `webscrapper/base.py`. Requests + lxml salvo que la web necesite JavaScript.
- Todo acceso a S3 pasa por `common/almacenamiento_s3.py`. Cada etapa devuelve un resumen con `bucket`, `prefijo`, `fecha`, `claves` y `fallos`, que es el evento de la siguiente.
- Los errores que paran una etapa se lanzan como `alm.ErrorEtapa`.
- Toda la infraestructura en `terraform/`, con prefijo `taller-b7-fondos-`. Todo rol nuevo lleva `permissions_boundary = local.limite_permisos`. No hacer `apply` salvo que se pida.
- Una etapa nueva: carpeta con `Dockerfile`, entrada en `terraform/etapas.tf` y estado en `terraform/step_functions.tf`.
- Antes de terminar: `pytest`, `ruff check .`, `terraform fmt -recursive terraform`, `terraform validate`.
- Sin credenciales en el repositorio. No hacer commit ni push salvo que se pida.
