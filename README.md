# Taller B7: del KID al dashboard en AWS

Pipeline que captura los KID (documentos de datos fundamentales) de fondos de inversión, extrae sus datos con un modelo de Amazon Bedrock y los deja listos para una base de datos, una API y una web.

Parte del [repositorio de referencia del curso](https://github.com/Ardark27/pipeline-fondos), que solo cubre Bestinver, y lo amplía a varias gestoras.

**Para empezar a trabajar:** [docs/PUESTA_EN_MARCHA.md](docs/PUESTA_EN_MARCHA.md) (accesos, permisos y flujo de equipo).

## Estado

| Fase del enunciado | Estado | Dónde |
|---|---|---|
| 1. Captura | Completa: 49 KID de 3 gestoras, descargados en AWS | `webscrapper/` |
| 2. Almacenamiento en S3 | Desplegado y con los PDF | `terraform/s3.tf` |
| 3. Extracción con IA | Probada con un KID de cada gestora; falta extraer los 49 | `pdf_markdown/`, `structured_output/` |
| 4. PostgreSQL | **Pendiente** | |
| 5. API | **Pendiente** | |
| 6. Aplicación web | Lambda con URL pública que sirve la página y lee Aurora; solo se ejecuta con visitas | `web/`, `terraform/web.tf` |
| 7. Terraform y GitHub Actions | Desplegado para las fases 1 a 3 | `terraform/`, `.github/workflows/` |

## Arquitectura

```
EventBridge Scheduler (mensual, una ejecución por gestora)
        │
        ▼
Step Functions: Descarga ──> Markdown (un PDF por invocación) ──> Extracción (Bedrock)
                   │             │                                    │
                   ▼             ▼                                    ▼
S3:            download/      markdown/                          extraction/
                                                                      │
                                         pendiente:  PostgreSQL ──> API ──> web
```

Dentro de cada carpeta de S3 la ruta es `<gestora>/<AAAAMMDD>/<slug>_<tipo>`.

## Gestoras

| Gestora | KID (1/12/2026) | Automática | Particularidad |
|---|---|---|---|
| Azvalor | 5 | Sí | El nombre del PDF lleva la fecha: la URL se lee del HTML |
| Cobas | 22 | Sí | Un KID por clase; el nombre del PDF se repite entre clases |
| Bestinver | 22 | No | Su `robots.txt` excluye los PDF (`Disallow: /*.pdf$`) |

Azvalor y Cobas suman 27 documentos de 2 fuentes; el enunciado pide 15 de 2.

**Bestinver** es una de las fuentes del enunciado, pero su `robots.txt` excluye los PDF. Por eso se lanza solo a mano, con un segundo de pausa y únicamente para los KID. No está en `gestoras_programadas` (`terraform/variables.tf`). Quedan fuera las subfichas de `otros/` y `sicav-luxemburguesas/`.

Para añadir otra gestora: crear `webscrapper/gestora_<nombre>.py` con `listar_fondos` y `leer_documentos`, registrarla en `GESTORAS` (`webscrapper/descargar_kids.py`) y añadir una prueba.

## Uso en local

```powershell
python -m venv venv
venv\Scripts\activate                 # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

pytest
ruff check .
python webscrapper/descargar_kids.py azvalor --listar      # no necesita AWS
python web/app.py                                          # web en localhost:8080; sin AWS, datos de ejemplo

aws login                                                  # credenciales temporales
$env:BUCKET_DATOS = "taller-b7-fondos-datos-<id de cuenta>"
python webscrapper/descargar_kids.py azvalor
python pdf_markdown/pdf_a_markdown.py --prefijo azvalor
python structured_output/extractor_kid.py --prefijo azvalor
```

## Decisiones

La conversión contrasta las reparaciones del Markdown con las líneas del PDF (incluido
el texto recuperado por OCR): reúne palabras partidas entre celdas, limpia marcas y
recoloca las frases de comisión de salida de Cobas sin cambiar sus importes ni excepciones.
Los ISIN fragmentados solo se unen si aparecen en el PDF y su dígito de control es válido.
El Markdown completo se guarda en S3; la extracción omite el anexo histórico de Cobas
cuando reconoce su cabecera después de «Otros datos de interés».

Para verificar un corpus local sin AWS ni llamadas a IA:

```powershell
python -m pdf_markdown.auditar_corpus .cache/corpus/download .cache/auditoria
```

El informe `.cache/auditoria/informe.json` comprueba la conservación de caracteres
(sin marcas ni separadores), los ISIN y que una segunda normalización no cambie el
resultado. Los documentos y la caché de OCR no se versionan. El recorte reduce caracteres
de entrada, pero no equivale por sí solo a un porcentaje de ahorro en tokens o dinero.

Las etapas 2 y 3 no repiten trabajo: cada Markdown guarda en sus metadatos de S3 el SHA-256 del
PDF y la versión de la conversión, y cada JSON el SHA-256 del Markdown, el modelo y la versión
de la extracción. La versión es una huella del propio código, así que un cambio en la conversión
o en el prompt regenera solo lo afectado sin tocar nada más; `sobrescribir` fuerza la repetición.
La evidencia de cada dato se busca ignorando espacios, marcas y separadores de tabla.

| Decisión | Motivo |
|---|---|
| Un fichero por gestora | Varias personas trabajan a la vez sin conflictos y una web que cambia no afecta a las demás |
| Fallar si no se encuentra ningún documento | Detecta que una web ha cambiado en vez de terminar sin datos |
| URL, fecha y SHA-256 en los metadatos de cada PDF | El enunciado pide saber de dónde viene y cuándo se descargó; el hash permite detectar cambios |
| User-Agent identificable y pausa entre peticiones | Scraping responsable |
| Reintentos solo ante errores temporales (429 y 5xx) | Un 403 o un 418 es una negativa de la web y no se insiste |
| Rechazar los PDF incompletos | Un documento cortado daría datos erróneos en la extracción |
| Salida estructurada con esquema JSON (Pydantic) y evidencia literal de cada campo | Lo exige el enunciado; la evidencia ayuda a detectar datos inventados |
| OIDC entre GitHub y AWS | No hay claves de AWS guardadas en GitHub |
| `terraform/bootstrap` separado | Un merge no puede ampliar los permisos del propio despliegue |

## Despliegue

Cada merge en `main` construye las imágenes que hayan cambiado y ejecuta `terraform apply`. Mientras no se configure AWS, el despliegue se omite sin fallar. La configuración inicial está en [docs/PUESTA_EN_MARCHA.md](docs/PUESTA_EN_MARCHA.md).
